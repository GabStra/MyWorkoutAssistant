"""Source selection clearance, pose fidelity and fixed-rig consistency metrics."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import statistics
from dataclasses import dataclass, field, replace
from exercise_motion_pkg.chunking import normalize_exercise_name
from .contact_exposures import is_stationary_contact
from exercise_motion_pkg.contact_sheet_guidance import CONTACT_SHEET_READING_INSTRUCTIONS
from .leg_geometry import HEEL_BEHIND_ANKLE_RATIO
from exercise_motion_pkg.kinematic_policy import DISTAL_STEP_BODY_RATIO, DISTAL_STEP_SPIKE_RATIO
from exercise_motion_pkg.model_response import parse_optional_bool
from exercise_motion_pkg.pose_fidelity import (
    _SOURCE_PHASE_ASSOCIATION_AUTHORITY, _percentile as numeric_percentile,
)
from exercise_motion_pkg.reconstruction_compat import loads_reconstruction_metadata
from exercise_motion_pkg.segment_detection import DetectionWindow, extract_json_object
from exercise_motion_pkg.source_review_authority import (
    SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITH_CONTRACT,
    SOURCE_CUT_SCORECARD_COMPLETENESS_ONLY_REJECT_REASONS,
)
from exercise_motion_pkg.target_motion import observable_motion_spec_requires_return
from exercise_motion_pkg.video_utils import read_basic_video_metadata
from .discovery_contract import (
    ExerciseEntry, exercise_motion_action_definition_is_trusted,
    exercise_motion_action_definition_review_reason, exercise_motion_contract_for_prompt,
    exercise_motion_contract_is_usable, exercise_motion_contract_prompt_identity_matches,
    exercise_motion_contract_prompt_sha256, exercise_motion_contract_uses_candidate_evidence, slugify,
)
from pathlib import Path
from typing import Any, Callable, Iterable
from .source_interval import (
    EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION, canonical_json_text, exact_phase_authority_sha256,
    exact_source_validation_effectively_passed, parse_optional_int,
)
from .source_pose_metrics import (
    DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT, SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD,
    SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
    SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD, clamp_unit, contract_completion_mode,
    file_sha256, is_point3, load_verified_source_pose_reference, parse_optional_float,
)


SOURCE_CUT_CONTACT_SHEET_CELL_WIDTH = 480
SOURCE_CUT_CONTACT_SHEET_FRAMES_PER_SHEET = 8
SOURCE_CUT_CONTACT_SHEET_JPEG_QUALITY = 90
DEFAULT_RANK_FRAME_WIDTH = 640
KINEMATIC_DISTAL_STEP_SPIKE_RATIO = DISTAL_STEP_SPIKE_RATIO
KINEMATIC_DISTAL_STEP_BODY_RATIO = DISTAL_STEP_BODY_RATIO
KINEMATIC_COORDINATED_SNAP_BODY_RATIO = 0.12
KINEMATIC_ANGLE_STEP_DEGREES = 25.0
KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER = 1.25
KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT = 2
KINEMATIC_BONE_LENGTH_VARIATION_RATIO = 0.18
KINEMATIC_BONE_LENGTH_BODY_RATIO = 0.06
SOURCE_SELECTION_POLICY_VERSION = 86
SOURCE_SELECTION_CLEARANCE_POLICY_VERSION = 2
SOURCE_OVERLAY_VISIBILITY_INSTRUCTIONS = (
    "Ignore the meaning of source text and logos, but assess their visual obstruction. "
    "Reject low_source_quality when a source overlay hides the joints, grip, support contacts, or implement path needed to verify the movement, including at either required boundary. "
    "Do not infer the obscured pose from later unobstructed frames. "
    "Unobstructive watermarks and review frame badges are not rejection reasons. "
)
KINEMATIC_CUT_STRATEGY = "kinematic_cycle"
SOURCE_CUT_MAX_CONFIRMATION_ATTEMPTS = 8
SOURCE_CUT_MAX_CONFIRMATION_REPAIR_EXPANSIONS = 3
SOURCE_CUT_KINEMATIC_SUBJECT_MOTION_REJECTION_REASONS = frozenset(
    {
        "source_cut_visual_jump",
    }
)
SOURCE_CUT_MIN_ACTIVE_FRAME_DIFF_RATIO = 0.10
SOURCE_CUT_MIN_P90_FRAME_DIFF = 0.008
SOURCE_CUT_MIN_STATIC_MAX_FRAME_DIFF = 0.010
SOURCE_CUT_WEAK_MOTION_MAX_FRAME_DIFF = 0.020
SOURCE_CUT_BOUNDARY_AUDIT_TILE_WIDTH = 480
SOURCE_CUT_BOUNDARY_AUDIT_JPEG_QUALITY = 92
MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO = 0.60
MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO = 0.45
MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO = 0.20
MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES = 75.0


@dataclass(frozen=True)
class LoopRanking:
    score: float
    reasons: list[str]
    raw_response: str | None = None
    payload: dict[str, Any] | None = None
    model_score: float | None = None
    continuity_score: float | None = None
    continuity_metrics: dict[str, Any] | None = None


@dataclass(frozen=True)
class SourceCutCandidate:
    candidate_id: str
    window: DetectionWindow
    frame_paths: list[Path]
    boundary_audit_frame_paths: list[Path] = field(default_factory=list)
    sample_frame_paths: list[Path] = field(default_factory=list)
    visual_integrity: dict[str, Any] = field(default_factory=dict)
    pose_prefilter: dict[str, Any] = field(default_factory=dict)
    motion_coverage: dict[str, Any] = field(default_factory=dict)
    chunking: dict[str, Any] = field(default_factory=dict)
    question_cache_dir: Path | None = None
    exercise_motion_contract: dict[str, Any] = field(default_factory=dict)


def payload_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item)]


def source_pair_review_inputs_are_current(
    ranking_payload: dict[str, Any], candidate: dict[str, Any], candidate_id: str,
    contract: dict[str, Any] | None,
) -> bool:
    """Bind a paired criterion to its own measured exposures, not a coarse one-cycle sheet window."""
    from exercise_motion_pkg.source_evidence import paired_cycle_requirements, resolve_paired_cycle_semantics
    proof = ranking_payload.get('sourceCutPairedActionReview') or {}
    context = (candidate.get('motionCoverage') or {}).get('pairedActionReviewContext') or {}
    members = (candidate.get('chunking') or {}).get('completeMemberIntervals')
    if not contract or not isinstance(members, list) or len(members) != 2:
        return False
    try:
        offset = float(context.get('sourceOffsetSeconds') or 0.0)
        once = contract.get("playbackMode") == "once"
        role_times = [members[0]['startSeconds'], members[0]['peakSeconds'], members[0]['endSeconds']]
        if once:
            role_times.append(members[1]['startSeconds'])
        role_times.extend([members[1]['peakSeconds'], members[1]['endSeconds']])
        paths = [Path(path) for path in proof.get('imagePaths', [])]
        return bool(
            normalize_source_cut_candidate_id(proof.get('candidateId')) == candidate_id
            and proof.get('memberIntervals') == members == context.get('memberIntervals')
            and float(candidate['startSeconds']) + offset == role_times[0]
            and float(candidate['endSeconds']) + offset == role_times[-1]
            and (members[0]['endSeconds'] <= members[1]['startSeconds'] if once
                 else members[0]['endSeconds'] == members[1]['startSeconds'])
            and context.get('roleTimes') == role_times
            and context.get('geometry', {}).get('memberPhaseChecksPassed') is True
            and (not any(row["id"] == "shared_hold" for row in paired_cycle_requirements(contract))
                 or (context["geometry"].get("sharedHoldEvidence") or {}).get("passed") is True)
            and (ranking_payload.get('sourceCutDeterministicConfirmationSelectedValidation') or {})
                .get('sourcePairExecutionUnit', {}).get('executionUnitComplete') is True
            and (ranking_payload.get('sourceCutDeterministicConfirmationSelectedValidation') or {})
                .get('sourcePairExecutionUnit', {}).get('requiredSourceExposuresRetained') is True
            and proof.get('sourceVideoSha256') == context.get('sourceVideoSha256')
                == ranking_payload.get('sourceCutReviewVideoSha256')
                == ranking_payload.get('sourceCutReviewVideoSha256After')
            and len(paths) == (6 if once else 5) and [str(path) for path in paths] == context.get('imagePaths')
            and proof.get('imageSha256') == context.get('imageSha256')
                == proof.get('imageSha256After') == [file_sha256(path) for path in paths]
            and resolve_paired_cycle_semantics(proof.get('answer'), paired_cycle_requirements(contract))['passed'])
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return False


def source_cut_review_frame_inputs_are_current(
    ranking_payload: dict[str, Any], candidate: dict[str, Any] | None,
    candidate_id: str,
    *, contract: dict[str, Any] | None = None,
) -> bool:
    if not isinstance(candidate, dict):
        return False
    paired_inputs_current = source_pair_review_inputs_are_current(
        ranking_payload, candidate, candidate_id, contract)
    if ((candidate.get('chunking') or {}).get('completeMemberIntervals')
            and not paired_inputs_current):
        return False
    before_rows = ranking_payload.get("sourceCutReviewFrameInputs")
    after_rows = ranking_payload.get("sourceCutReviewFrameInputsAfter")
    if not isinstance(before_rows, list) or not isinstance(after_rows, list):
        return False
    before = next((row for row in before_rows if isinstance(row, dict)
                   and normalize_source_cut_candidate_id(row.get("candidateId")) == candidate_id), None)
    after = next((row for row in after_rows if isinstance(row, dict)
                  and normalize_source_cut_candidate_id(row.get("candidateId")) == candidate_id), None)
    if not isinstance(before, dict) or before != after:
        return False
    if (
        parse_optional_float(before.get("startSeconds")) is None
        or parse_optional_float(before.get("endSeconds")) is None
        or ((abs(float(before["startSeconds"]) - float(candidate.get("startSeconds"))) > 0.05
             or abs(float(before["endSeconds"]) - float(candidate.get("endSeconds"))) > 0.05)
            and not paired_inputs_current)
    ):
        return False
    expected_frame_paths = [str(Path(path).resolve()) for path in candidate.get("framePaths") or []]
    expected_samples = [str(Path(path).resolve()) for path in candidate.get("sampleFramePaths") or []]
    expected_endpoints = list(dict.fromkeys(
        ([expected_samples[0]] if expected_samples else [])
        + ([expected_samples[-1]] if expected_samples else [])
    ))
    if (
        before.get("framePaths") != expected_frame_paths
        or before.get("endpointFramePaths") != expected_endpoints
    ):
        return False
    profile = before.get("extractionProfile")
    if not isinstance(profile, dict):
        return False
    try:
        expected_profile_sha256 = hashlib.sha256(json.dumps(
            profile, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")).hexdigest()
        images = before.get("images")
        expected_paths = list(dict.fromkeys([*expected_frame_paths, *expected_endpoints]))
        if not isinstance(images, list) or [str(Path(row["path"]).resolve()) for row in images] != expected_paths:
            return False
        return bool(
            profile.get("renderer") == "render_video_window_contact_sheet"
            and profile.get("profileVersion") == 1
            and profile.get("sourceSelectionPolicyVersion") == SOURCE_SELECTION_POLICY_VERSION
            and profile.get("maxFrameWidth") == DEFAULT_RANK_FRAME_WIDTH
            and profile.get("contactSheetTileWidth") == SOURCE_CUT_CONTACT_SHEET_CELL_WIDTH
            and profile.get("contactSheetFramesPerSheet") == SOURCE_CUT_CONTACT_SHEET_FRAMES_PER_SHEET
            and profile.get("contactSheetJpegQuality") == SOURCE_CUT_CONTACT_SHEET_JPEG_QUALITY
            and profile.get("boundaryAuditTileWidth") == SOURCE_CUT_BOUNDARY_AUDIT_TILE_WIDTH
            and profile.get("boundaryAuditJpegQuality") == SOURCE_CUT_BOUNDARY_AUDIT_JPEG_QUALITY
            and int(profile.get("frameCount", 0)) > 0
            and before.get("extractionProfileSha256") == expected_profile_sha256
            and all(
                isinstance(row, dict)
                and str(Path(row.get("path") or "").resolve()) == expected_path
                and isinstance(row.get("sha256"), str)
                and file_sha256(Path(expected_path)) == row["sha256"]
                for row, expected_path in zip(images, expected_paths)
            )
        )
    except (OSError, TypeError, ValueError, KeyError):
        return False


SOURCE_CUT_CHILD_REVIEW_POLICY_VERSION = 4
SOURCE_CUT_CHILD_REVIEW_CANDIDATE_ALIAS = "A"
SOURCE_CUT_CHILD_REVIEW_RECEIPT_RELATIVE_PATH = (
    Path("child_semantic_review")
    / f"policy-v{SOURCE_CUT_CHILD_REVIEW_POLICY_VERSION}"
    / "semantic_review.json"
)
SOURCE_CUT_CHILD_REVIEW_ENDPOINT_TOLERANCE_SECONDS = 0.05
SOURCE_CUT_CHILD_REVIEW_PROMPT_SUFFIX = (
    "\nThe attached child overview reuses the retained in-window source samples. "
    "Tile timestamps are verified source-frame presentation times; the first and "
    "last tiles show the first and last included source exposures."
)
SOURCE_CUT_CHILD_REVIEW_EXTENSION_PROMPT_SUFFIX = (
    "\nThis candidate extends a previously reviewed interval. Cite at least one "
    "phase evidence frame from the extension region outside the retained interval."
)


class SourceCutChildReviewClearanceError(RuntimeError):
    """The retained child semantic review does not clear the selected cut."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def build_source_cut_child_review_prompt(
    *,
    exercise_name: str,
    candidate_title: str,
    candidate: SourceCutCandidate,
    exercise_motion_contract: dict[str, Any] | None,
    extension: bool,
    source_reference_context: dict[str, Any] | None = None,
) -> str:
    """Render the child prompt with code-owned short candidate/frame aliases.

    The model must copy frame references into its answer. A long candidate id
    repeated for every cited tile inflates output enough to truncate otherwise
    valid JSON. Aliases are request-local: the prompt uses ``A`` and
    ``A:<tile>`` while the receipt and all downstream authority keep real IDs.
    """
    alias_candidate = replace(
        candidate, candidate_id=SOURCE_CUT_CHILD_REVIEW_CANDIDATE_ALIAS,
    )
    prompt = build_source_cut_candidate_choice_prompt(
        exercise_name=exercise_name,
        candidate_title=candidate_title,
        candidate=alias_candidate,
        exercise_motion_contract=exercise_motion_contract,
        source_reference_context=source_reference_context,
    )
    prompt += SOURCE_CUT_CHILD_REVIEW_PROMPT_SUFFIX
    if extension:
        prompt += SOURCE_CUT_CHILD_REVIEW_EXTENSION_PROMPT_SUFFIX
    return prompt


def parse_source_cut_child_scorecard_response(
    raw_response: str,
    candidate: SourceCutCandidate,
    parser: Callable[[str, SourceCutCandidate], LoopRanking | None],
    *,
    required_fields: set[str] | None = None,
) -> tuple[LoopRanking | None, str | None]:
    """Require strict child JSON before invoking the permissive legacy parser."""
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        value = json.loads(raw_response, object_pairs_hook=unique_object)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None, "invalid_json"
    rows = value.get("candidates") if isinstance(value, dict) else None
    if (
        not isinstance(rows, list)
        or len(rows) != 1
        or not isinstance(rows[0], dict)
        or normalize_source_cut_candidate_id(rows[0].get("id")) != candidate.candidate_id
    ):
        return None, "invalid_scorecard_shape"
    missing_fields = (required_fields or set()) - set(rows[0])
    if missing_fields:
        return None, "scorecard_schema_missing_fields"
    ranking = parser(raw_response, candidate)
    return (ranking, None) if ranking is not None else (None, "scorecard_schema_rejected")


def source_cut_child_scorecard_required_fields(
    candidate: SourceCutCandidate,
    *,
    equipment_required: bool,
) -> set[str]:
    fields = {
        "id", "approved", "confidence", "completeMovement", "startBoundaryClean",
        "finishBoundaryClean", "setupOrFiller", "namedEquipmentEngagedStatus",
        "reject", "note", "identityMatch", "identityEvidence", "boundaryEvidence",
        "qualityEvidence",
    }
    topology = movement_topology_from_contract(candidate.exercise_motion_contract)
    if topology is not None:
        fields.add("phaseEvidence")
        if topology.get("endpointEvidenceRequired", True):
            fields.update({"startStateMatch", "endStateMatch"})
    if equipment_required:
        fields.add("equipmentEvidence")
    return fields

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def source_cut_child_review_sample_coverage(
    timestamps: list[float],
    *,
    start_seconds: float,
    end_seconds: float,
    maximum_gap: float,
) -> dict[str, Any]:
    """Require sampled endpoints, unique instants and no interior unreviewed hole."""
    def reject(reason: str) -> None:
        raise SourceCutChildReviewClearanceError(reason)

    ordered = sorted(timestamps)
    if not ordered:
        reject("child_semantic_review_samples_missing")
    if len({round(value, 6) for value in ordered}) != len(ordered):
        reject("child_semantic_review_duplicate_samples")
    tolerance = SOURCE_CUT_CHILD_REVIEW_ENDPOINT_TOLERANCE_SECONDS
    if ordered[0] > start_seconds + tolerance:
        reject("child_semantic_review_start_not_sampled")
    if ordered[-1] < end_seconds - tolerance:
        reject("child_semantic_review_end_not_sampled")
    gaps = [right - left for left, right in zip(ordered, ordered[1:])]
    if any(gap > maximum_gap + 0.001 for gap in gaps):
        reject("child_semantic_review_sample_gap_exceeded")
    return {
        "sampleCount": len(ordered),
        "sampleSpanSeconds": {"start": ordered[0], "end": ordered[-1]},
        "maximumObservedAdjacentSampleGapSeconds": max(gaps) if gaps else 0.0,
    }


def source_cut_child_review_window_matches(
    value: Any, start_seconds: float | None, end_seconds: float | None
) -> bool:
    if not isinstance(value, dict) or start_seconds is None or end_seconds is None:
        return False
    actual_start = parse_optional_float(value.get("start"))
    actual_end = parse_optional_float(value.get("end"))
    return (
        actual_start is not None
        and actual_end is not None
        and abs(actual_start - start_seconds) <= 0.001
        and abs(actual_end - end_seconds) <= 0.001
    )


def source_cut_child_review_raw_responses(receipt: dict[str, Any]) -> list[str]:
    raws: list[str] = []
    raw = receipt.get("rawResponse")
    if isinstance(raw, str) and raw.strip():
        raws.append(raw)
    corrections = receipt.get("citationCorrectionRawResponses")
    if isinstance(corrections, list):
        for item in corrections:
            if isinstance(item, str) and item.strip():
                raws.append(item)
            elif isinstance(item, dict):
                for key in ("rawResponse", "response", "correctedResponse"):
                    value = item.get(key)
                    if isinstance(value, str) and value.strip():
                        raws.append(value)
                        break
    return raws


def source_cut_child_semantic_review_clearance(
    exact_attempt: dict[str, Any] | None,
    *,
    selected_candidate_id: str,
    selected_start_seconds: float | None,
    selected_end_seconds: float | None,
    selected_segment_sha256: str | None,
    detection_source_video_path: Path | None,
    expected_exercise_name: str,
    expected_contract: dict[str, Any],
    receipt_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Re-bind a retained child review receipt to the current selected cut.

    Stored booleans are never trusted on their own: the retained ``rawResponse``
    (and any citation corrections) are reparsed with the current contract and
    must reproduce the stored candidate row exactly. The retained prompt must
    also equal a fresh render from the current contract and review frames.
    """

    def require(condition: bool, reason: str) -> None:
        if not condition:
            raise SourceCutChildReviewClearanceError(reason)

    require(isinstance(exact_attempt, dict), "exact_attempt_missing")
    assert isinstance(exact_attempt, dict)
    require(exact_attempt.get("passed") is True, "exact_attempt_not_passed")
    require(
        normalize_source_cut_candidate_id(exact_attempt.get("candidateId"))
        == selected_candidate_id,
        "exact_attempt_candidate_mismatch",
    )
    attempt_start = parse_optional_float(exact_attempt.get("startSeconds"))
    attempt_end = parse_optional_float(exact_attempt.get("endSeconds"))
    require(
        attempt_start is not None
        and attempt_end is not None
        and selected_start_seconds is not None
        and selected_end_seconds is not None
        and abs(attempt_start - selected_start_seconds) <= 0.001
        and abs(attempt_end - selected_end_seconds) <= 0.001,
        "exact_attempt_window_mismatch",
    )
    require(
        bool(selected_segment_sha256)
        and exact_attempt.get("candidateVideoSha256") == selected_segment_sha256,
        "exact_attempt_video_hash_mismatch",
    )
    approval = exact_attempt.get("childSemanticApproval")
    require(isinstance(approval, dict), "child_semantic_approval_missing")
    assert isinstance(approval, dict)
    require(
        approval.get("approved") is True
        and normalize_source_cut_candidate_id(approval.get("candidateId"))
        == selected_candidate_id
        and normalize_source_cut_candidate_id(approval.get("semanticApprovalOwner"))
        == selected_candidate_id,
        "child_semantic_approval_mismatch",
    )
    materialized_path = exact_attempt.get("materializedVideoPath")
    require(bool(materialized_path), "child_semantic_review_receipt_path_unresolved")
    receipt_path = (
        Path(str(materialized_path)).expanduser().parent
        / SOURCE_CUT_CHILD_REVIEW_RECEIPT_RELATIVE_PATH
    )
    bound_path = approval.get("reviewReceiptPath")
    if bound_path:
        require(
            Path(str(bound_path)).expanduser().resolve() == receipt_path.resolve(),
            "child_semantic_review_receipt_path_mismatch",
        )
    if receipt_override is None:
        require(receipt_path.is_file(), "child_semantic_review_receipt_missing")
        receipt_bytes = receipt_path.read_bytes()
        try:
            receipt = json.loads(receipt_bytes)
        except (ValueError, json.JSONDecodeError):
            raise SourceCutChildReviewClearanceError(
                "child_semantic_review_receipt_invalid"
            )
        receipt_sha256: str | None = hashlib.sha256(receipt_bytes).hexdigest()
    else:
        receipt = copy.deepcopy(receipt_override)
        receipt_sha256 = None
    require(isinstance(receipt, dict), "child_semantic_review_receipt_invalid")
    assert isinstance(receipt, dict)
    require(
        receipt.get("childReviewPolicyVersion") == SOURCE_CUT_CHILD_REVIEW_POLICY_VERSION,
        "child_semantic_review_policy_version_mismatch",
    )
    bound_sha = approval.get("reviewReceiptSha256")
    if bound_sha and receipt_sha256:
        require(
            bound_sha == receipt_sha256,
            "child_semantic_review_receipt_hash_mismatch",
        )
    require(
        receipt.get("status") == "parsed",
        "child_semantic_review_receipt_not_parsed",
    )
    require(
        normalize_source_cut_candidate_id(receipt.get("candidateId"))
        == selected_candidate_id,
        "child_semantic_review_receipt_candidate_mismatch",
    )
    require(
        source_cut_child_review_window_matches(
            receipt.get("candidateWindowSourceSeconds"),
            selected_start_seconds,
            selected_end_seconds,
        ),
        "child_semantic_review_receipt_window_mismatch",
    )
    expected_source_sha256 = None
    if detection_source_video_path is not None:
        source_path = Path(detection_source_video_path).expanduser()
        if source_path.is_file():
            expected_source_sha256 = file_sha256(source_path)
    require(
        expected_source_sha256 is not None,
        "child_semantic_review_source_video_unavailable",
    )
    require(
        receipt.get("sourceVideoSha256") == expected_source_sha256,
        "child_semantic_review_source_video_hash_mismatch",
    )

    review_frames = receipt.get("reviewFrames")
    require(
        isinstance(review_frames, list) and bool(review_frames),
        "child_semantic_review_frames_missing",
    )
    assert isinstance(review_frames, list)
    review_frame_sha256: set[str] = set()
    normalized_review_frames: list[dict[str, str]] = []
    review_frame_paths: list[Path] = []
    for frame in review_frames:
        require(
            isinstance(frame, dict)
            and bool(frame.get("path"))
            and bool(frame.get("sha256")),
            "child_semantic_review_frame_invalid",
        )
        assert isinstance(frame, dict)
        frame_path = Path(str(frame["path"])).expanduser()
        require(frame_path.is_file(), "child_semantic_review_frame_missing")
        require(
            file_sha256(frame_path) == frame["sha256"],
            "child_semantic_review_frame_hash_mismatch",
        )
        review_frame_sha256.add(str(frame["sha256"]))
        review_frame_paths.append(frame_path)
        normalized_review_frames.append(
            {"path": str(frame_path.resolve()), "sha256": str(frame["sha256"])}
        )

    row = receipt.get("matchingCandidateRow")
    require(isinstance(row, dict), "child_semantic_review_row_missing")
    assert isinstance(row, dict)
    require(
        normalize_source_cut_candidate_id(row.get("id")) == selected_candidate_id,
        "child_semantic_review_row_candidate_mismatch",
    )
    require(row.get("passed") is True, "child_semantic_review_row_not_passed")
    require(
        str(row.get("identityMatch") or "").casefold() == "match",
        "child_semantic_review_row_identity_mismatch",
    )
    require(
        not (row.get("rejectionReasons") or []),
        "child_semantic_review_row_has_rejections",
    )
    confidence = parse_source_cut_scorecard_score(row.get("confidence"))
    require(
        confidence is not None
        and confidence >= SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITH_CONTRACT,
        "child_semantic_review_row_low_confidence",
    )

    candidate = SourceCutCandidate(
        candidate_id=selected_candidate_id,
        window=DetectionWindow(
            index=0,
            start_seconds=float(selected_start_seconds),
            end_seconds=float(selected_end_seconds),
        ),
        frame_paths=list(review_frame_paths),
        sample_frame_paths=list(review_frame_paths),
        exercise_motion_contract=expected_contract,
    )
    child_prompt = build_source_cut_child_review_prompt(
        exercise_name=expected_exercise_name,
        candidate_title="",
        candidate=candidate,
        exercise_motion_contract=expected_contract,
        extension=False,
    )
    receipt_prompt = receipt.get("prompt")
    require(
        isinstance(receipt_prompt, str) and bool(receipt_prompt),
        "child_semantic_review_prompt_missing",
    )
    require(
        receipt_prompt
        in {child_prompt, child_prompt + SOURCE_CUT_CHILD_REVIEW_EXTENSION_PROMPT_SUFFIX},
        "child_semantic_review_contract_prompt_mismatch",
    )

    required_equipment = (
        ", ".join(two_scale_required_equipment_names(
            expected_exercise_name, expected_contract))
        or "none"
    )
    equipment_requirements = two_scale_equipment_role_requirements(
        expected_exercise_name, expected_contract
    )
    required_response_fields = source_cut_child_scorecard_required_fields(
        candidate, equipment_required=bool(equipment_requirements),
    )
    reparsed_rows: list[dict[str, Any]] = []
    for raw in source_cut_child_review_raw_responses(receipt):
        ranking, response_error = parse_source_cut_child_scorecard_response(
            raw,
            candidate,
            lambda value, parsed: parse_source_cut_candidate_choice(
                value,
                [parsed],
                has_contract=True,
                exercise_motion_contract=expected_contract,
                required_equipment=required_equipment,
                require_identity_evidence=True,
                equipment_timing_requirement_ids=[
                    f"equipment_{index + 1}"
                    for index, _ in enumerate(equipment_requirements)
                ],
                source_time_offset_seconds=0.0,
            ),
            required_fields=required_response_fields,
        )
        require(response_error is None, "child_semantic_review_raw_response_invalid")
        payload = (
            ranking.payload
            if ranking is not None and isinstance(ranking.payload, dict)
            else None
        )
        fresh_row = next(
            (
                item
                for item in (payload or {}).get("sourceCutScorecardCandidates") or []
                if isinstance(item, dict)
                and normalize_source_cut_candidate_id(item.get("id"))
                == selected_candidate_id
            ),
            None,
        )
        if fresh_row is not None:
            reparsed_rows.append(fresh_row)
    require(
        bool(reparsed_rows), "child_semantic_review_raw_response_unparseable"
    )
    require(
        any(canonical_json_text(fresh) == canonical_json_text(row)
            for fresh in reparsed_rows),
        "child_semantic_review_raw_response_row_mismatch",
    )

    topology = row.get("movementTopologyEvidence")
    phase = topology.get("phaseTimingEvidence") if isinstance(topology, dict) else None
    require(isinstance(phase, dict), "child_semantic_review_topology_missing")
    assert isinstance(phase, dict)
    require(
        normalize_source_cut_candidate_id(phase.get("candidateId"))
        == selected_candidate_id,
        "child_semantic_review_phase_candidate_mismatch",
    )
    require(
        source_cut_child_review_window_matches(
            phase.get("candidateWindowSourceSeconds"),
            selected_start_seconds,
            selected_end_seconds,
        ),
        "child_semantic_review_phase_window_mismatch",
    )
    bins = phase.get("sampleBinsById")
    require(
        isinstance(bins, dict) and bool(bins),
        "child_semantic_review_sample_bins_missing",
    )
    assert isinstance(bins, dict)
    timestamps: list[float] = []
    for bin_id, bin_row in bins.items():
        require(
            isinstance(bin_row, dict) and isinstance(bin_row.get("sampleBins"), list),
            f"child_semantic_review_bin_invalid:{bin_id}",
        )
        assert isinstance(bin_row, dict)
        for sample in bin_row["sampleBins"]:
            require(isinstance(sample, dict), "child_semantic_review_sample_invalid")
            frame_id = str(sample.get("frameId") or "")
            sheet_sha = sample.get("sheetSha256")
            timestamp = parse_optional_float(sample.get("sourceTimestampSeconds"))
            require(
                bool(frame_id) and bool(sheet_sha) and timestamp is not None,
                "child_semantic_review_sample_invalid",
            )
            require(
                str(sheet_sha) in review_frame_sha256,
                "child_semantic_review_sample_sheet_unknown",
            )
            assert timestamp is not None
            require(
                selected_start_seconds - 0.001
                <= timestamp
                <= selected_end_seconds + 0.001,
                "child_semantic_review_sample_outside_window",
            )
            timestamps.append(timestamp)
    maximum_gap = parse_optional_float(
        phase.get("maximumAllowedAdjacentSampleGapSeconds")
    )
    require(
        maximum_gap is not None and maximum_gap > 0.0,
        "child_semantic_review_sample_gap_unavailable",
    )
    assert maximum_gap is not None
    coverage = source_cut_child_review_sample_coverage(
        timestamps,
        start_seconds=float(selected_start_seconds),
        end_seconds=float(selected_end_seconds),
        maximum_gap=maximum_gap,
    )

    return {
        "authority": "exact_child_semantic_review",
        "candidateId": selected_candidate_id,
        "candidateWindowSourceSeconds": {
            "start": selected_start_seconds,
            "end": selected_end_seconds,
        },
        "sourceVideoSha256": expected_source_sha256,
        "reviewReceiptPath": str(receipt_path.resolve()),
        "reviewReceiptSha256": receipt_sha256,
        "reviewFrames": normalized_review_frames,
        "reviewFramesSha256": hashlib.sha256(
            canonical_json_text(normalized_review_frames).encode("utf-8")
        ).hexdigest(),
        "matchingCandidateRowSha256": hashlib.sha256(
            canonical_json_text(row).encode("utf-8")
        ).hexdigest(),
        "reparsedMatchingCandidateRowSha256": hashlib.sha256(
            canonical_json_text(reparsed_rows[0]).encode("utf-8")
        ).hexdigest(),
        "reviewPromptSha256": hashlib.sha256(
            receipt_prompt.encode("utf-8")
        ).hexdigest(),
        "exerciseName": expected_exercise_name,
        "exerciseMotionContractPromptSha256": exercise_motion_contract_prompt_sha256(
            expected_contract
        ),
        "identityMatch": row.get("identityMatch"),
        "confidence": confidence,
        **coverage,
        "maximumAllowedAdjacentSampleGapSeconds": maximum_gap,
        "semanticApprovalOwner": approval.get("semanticApprovalOwner"),
    }


def _connected_phase_content(metrics: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metrics.items()
            if key not in {"sourceVideoPath", "sourcePoseReferencePath"}}


def _connected_refreshed_phase_metrics(manifest: dict[str, Any]) -> dict[str, Any] | None:
    digest = manifest["connectedExactCutReview"].get("refreshedPhaseMetricsSha256")
    if digest is None:
        return None
    workspace = Path(manifest["selectedSegmentPath"]).parent.parent
    path = workspace / "segment_detection" / "exact_source_phase_validation.json"
    metrics = json.loads(path.read_bytes())["metrics"]
    if (hashlib.sha256(canonical_json_text(_connected_phase_content(metrics)).encode()).hexdigest()
            != digest):
        raise ValueError("connected_refreshed_phase_changed")
    return metrics


def connected_exact_cut_clearance(
    manifest: dict[str, Any], *, selected_sha: str, contract: dict[str, Any],
) -> dict[str, Any]:
    """Verify a retained full-cut connected review, not a discovery scorecard."""
    from .source_evidence import POLICY_VERSION
    from .source_frame_clock import full_cut_interval_matches_clock, load_verified_source_frame_clock

    def require(condition: bool, reason: str) -> None:
        if not condition:
            raise ValueError(reason)

    pin = manifest["connectedExactCutReview"]
    if "productionCheckpoint" in pin:
        return _connected_production_checkpoint_clearance(
            manifest, selected_sha=selected_sha, contract=contract,
        )
    require("pendingFootEvidence" not in pin, "connected_pending_foot_evidence_requires_checkpoint")
    receipt_path = Path(pin["path"])
    raw = receipt_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin["sha256"], "connected_review_changed")
    receipt = json.loads(raw)
    review = receipt["review"]
    execution = review["gates"]["structuredEvidence"]["correction"]["executionSequence"]
    require(review["passed"] is True and review["reviewStatus"] == "passed"
            and review["sourceEvidencePolicyVersion"] == POLICY_VERSION
            and execution["passed"] is True
            and all(value == "observed" for value in execution["response"].values())
            and bool(execution["response"]), "connected_review_not_passed")
    require(hashlib.sha256(json.dumps(execution["boundEvidence"], sort_keys=True,
            separators=(",", ":")).encode()).hexdigest() == execution["executionEvidenceSha256"],
            "connected_execution_evidence_changed")
    require(exercise_motion_contract_prompt_identity_matches(review["exerciseMotionContract"], contract),
            "connected_review_contract_changed")
    binding_path = Path(pin["bindingPath"])
    raw = binding_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == receipt["bindingSha256"], "connected_pose_binding_changed")
    binding = json.loads(raw)
    cut = Path(manifest["detectionSourceVideoPath"])
    clock_path = source_frame_clock_path_for_video(cut)
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=cut)
    require(file_sha256(clock_path) == binding["clockFileSha256"]
            and clock["outputVideoSha256"] == binding["sourceVideoSha256"] == selected_sha
            and file_sha256(Path(clock["sourceVideoPath"])) == clock["sourceVideoSha256"],
            "connected_review_clock_changed")
    span = manifest["selectedSpan"]
    require(full_cut_interval_matches_clock(clock, *review["sourceIntervalSeconds"])
            and full_cut_interval_matches_clock(clock, span["startSeconds"], span["endSeconds"]),
            "connected_review_does_not_cover_full_cut")
    require(receipt["equipmentOutput"] == binding["equipmentOutput"] == []
            and receipt["sourceContactPolicy"] == binding["sourceContactPolicy"] == "inferred_only",
            "connected_review_output_policy_changed")
    metrics = manifest["exactSourcePhaseValidation"]
    phase_path = Path(binding["phaseReceiptPath"])
    pose_path = Path(metrics["sourcePoseReferencePath"])
    require(file_sha256(phase_path) == binding["phaseReceiptSha256"]
            and file_sha256(pose_path) == metrics["sourcePoseReferenceSha256"]
            == binding["sourcePoseReferenceSha256"], "connected_review_pose_changed")
    original_metrics = json.loads(phase_path.read_bytes())["metrics"]
    require(_connected_phase_content(metrics) == _connected_phase_content(original_metrics),
            "connected_review_phase_changed")
    refreshed = _connected_refreshed_phase_metrics(manifest)
    if refreshed is not None:
        require(refreshed.get("sourceVideoSha256") == selected_sha
                and refreshed.get("sourcePoseReferenceSha256") == binding["sourcePoseReferenceSha256"]
                and refreshed.get("validationPolicyVersion") == EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION
                and exact_source_validation_effectively_passed(refreshed),
                "connected_refreshed_phase_not_cleared")
    pose = json.loads(pose_path.read_bytes())["pose"]
    require(pose["sourceFrameClockSha256"] == binding["sourceFrameClockSha256"]
            and len(pose["frames"]) == binding["verifiedPoseSampleCount"], "connected_review_pose_clock_changed")
    for role in receipt["exactRoles"].values():
        ordinal = role["outputFrameOrdinal"]
        require(role["outputVideoSha256"] == selected_sha
                and role["parentVideoSha256"] == clock["sourceVideoSha256"]
                and role["clockSha256"] == binding["sourceFrameClockSha256"]
                and clock["frames"][ordinal]["sourceFrameIndex"] == role["parentFrameIndex"]
                and file_sha256(Path(role["imagePath"])) == role["imageSha256"],
                "connected_review_role_changed")
    return {"reviewReceiptPath": str(receipt_path), "reviewReceiptSha256": pin["sha256"],
            "executionEvidenceSha256": execution["executionEvidenceSha256"],
            "parentVideoSha256": clock["sourceVideoSha256"],
            "sourceContactPolicy": "inferred_only", "equipmentOutput": []}


def _read_connected_pinned_json(pin: dict[str, Any]) -> dict[str, Any]:
    raw = Path(pin["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin["sha256"]:
        raise ValueError("connected_review_input_changed")
    return loads_reconstruction_metadata(raw)


def _connected_pending_foot_evidence(pin: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    """Read the independent operand, never a plan that hashes its own manifest."""
    if "pendingSupport" in pin:
        raise ValueError("connected_pending_support_authority_ambiguous")
    evidence = _read_connected_pinned_json(pin["pendingFootEvidence"])
    if not isinstance(evidence, dict) or evidence != original.get("sourceFootSupportEvidence"):
        raise ValueError("connected_pending_foot_evidence_not_from_phase")
    return evidence


def _connected_production_checkpoint_clearance(
    manifest: dict[str, Any], *, selected_sha: str, contract: dict[str, Any],
) -> dict[str, Any]:
    """Bind the unmodified production review and phase receipts to their exact cut."""
    from .source_evidence import POLICY_VERSION
    from .source_frame_clock import (
        full_cut_interval_matches_clock, load_verified_source_frame_clock,
        verify_byte_identical_cut_clock_mapping,
    )
    from .stage_cache import load_stage

    def require(condition: bool, reason: str) -> None:
        if not condition:
            raise ValueError(reason)

    pin = manifest["connectedExactCutReview"]
    review = _read_connected_pinned_json(pin)
    checkpoint = pin["productionCheckpoint"]
    _read_connected_pinned_json(checkpoint)
    cached = load_stage(Path(checkpoint["path"]), review["sourceReviewCache"]["key"])
    require(cached is not None and
            {k: v for k, v in cached.items() if k != "sourceReviewCache"} ==
            {k: v for k, v in review.items() if k != "sourceReviewCache"},
            "connected_production_checkpoint_changed")
    require(exercise_motion_contract_prompt_identity_matches(review["exerciseMotionContract"], contract),
            "connected_review_contract_changed")
    structured = review["gates"]["structuredEvidence"]
    execution = structured["correction"]["executionSequence"]
    require(review["passed"] is True and review["reviewStatus"] == "passed"
            and review["sourceEvidencePolicyVersion"] == POLICY_VERSION
            and not review["missingEvidenceReasons"] and not review["rejectionReasons"]
            and structured["passed"] is True and execution["passed"] is True
            and bool(execution["response"])
            and all(value == "observed" for value in execution["response"].values()),
            "connected_review_not_passed")
    require(hashlib.sha256(canonical_json_text(execution["boundEvidence"]).encode()).hexdigest()
            == execution["executionEvidenceSha256"], "connected_execution_evidence_changed")
    cut = Path(manifest["detectionSourceVideoPath"])
    clock_path = source_frame_clock_path_for_video(cut)
    require(file_sha256(clock_path) == pin["clockSha256"], "connected_review_clock_changed")
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=cut)
    require(clock["outputVideoSha256"] == selected_sha
            and file_sha256(Path(manifest["sourceVideoPath"])) == clock["sourceVideoSha256"],
            "connected_review_video_changed")
    selected_cut = Path(manifest["selectedSegmentPath"])
    if selected_cut.resolve() != cut.resolve():
        verify_byte_identical_cut_clock_mapping(clock, selected_video_path=selected_cut)
    span = manifest["selectedSpan"]
    require(full_cut_interval_matches_clock(clock, *review["sourceIntervalSeconds"])
            and full_cut_interval_matches_clock(clock, span["startSeconds"], span["endSeconds"]),
            "connected_review_does_not_cover_full_cut")
    exposures = [row for row in review["frameInventory"] if row["sampling"] == "uniform"]
    require(bool(exposures) and all(row.get("sourceVideoSha256") == selected_sha
            for row in exposures), "connected_review_video_changed")
    original = _read_connected_pinned_json(pin["phaseReceipt"])["metrics"]
    metrics = manifest["exactSourcePhaseValidation"]
    evidence = (
        _connected_pending_foot_evidence(pin, original) if "pendingFootEvidence" in pin
        else _read_connected_pinned_json(pin["pendingSupport"])["evidence"]
    )
    expected_metrics = {
        **original, "sourcePoseReferencePromoted": True,
        "sourceFootSupportEvidence": evidence,
    }
    pose_path = Path(metrics["sourcePoseReferencePath"])
    require(original["sourceVideoSha256"] == selected_sha
            and exact_source_validation_effectively_passed(original)
            and _connected_phase_content(metrics) == _connected_phase_content(expected_metrics)
            and file_sha256(pose_path) == original["sourcePoseReferenceSha256"]
            and source_pose_reference_from_phase_metrics(original, source_video_path=cut) is not None,
            "connected_review_phase_changed")
    return {"reviewReceiptPath": pin["path"], "reviewReceiptSha256": pin["sha256"],
            "executionEvidenceSha256": execution["executionEvidenceSha256"],
            "parentVideoSha256": clock["sourceVideoSha256"],
            "sourceContactPolicy": "inferred_only", "equipmentOutput": []}


def _exact_cycle_review_duration(video: Path, start: float, end: float) -> float:
    """Keep the original crop coordinates separate from the decoded clip clock."""
    from .source_frame_clock import full_cut_interval_matches_clock, load_verified_source_frame_clock

    metadata = read_basic_video_metadata(video)
    duration = end - start
    media_duration = metadata.duration_seconds
    if (
        not math.isfinite(duration) or not math.isfinite(media_duration)
        or metadata.fps <= 0 or metadata.frame_count <= 0
        or duration <= (metadata.frame_count - 1) / metadata.fps
        or duration > media_duration + 0.5 / metadata.fps
    ):
        raise ValueError("Exact cycle interval does not cover the decoded frame timeline.")
    if duration > media_duration:
        # A half-open crop can contain fewer whole frames than its nominal
        # duration. Only bind the shorter interval when the verified clock
        # identifies this very crop and all its output exposures.
        clock = load_verified_source_frame_clock(
            source_frame_clock_path_for_video(video), expected_video_path=video,
        )
        if (
            (clock.get("cropStartSeconds"), clock.get("cropEndSeconds")) != (start, end)
            or not full_cut_interval_matches_clock(clock, 0.0, media_duration)
        ):
            raise ValueError("Exact cycle crop does not match the materialized frame clock.")
        return media_duration
    return duration


def source_selection_clearance_for_workspace(
    source_workspace: Path, *, required: bool, explicitly_disabled: bool = False,
    expected_exercise_name: str | None = None,
    expected_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recheck source-stage authority from its retained candidate workspace."""
    source_manifest_path = source_workspace / "segment_detection" / "segment_selection.json"
    try:
        manifest_bytes = source_manifest_path.read_bytes()
        source_manifest = loads_reconstruction_metadata(manifest_bytes)
    except (OSError, ValueError, json.JSONDecodeError):
        source_manifest = None
        manifest_bytes = b""
    if not isinstance(source_manifest, dict):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "reason": (
                "source_selection_manifest_missing"
                if required
                else "source_validation_disabled_without_non_source_lineage_evidence"
            ),
        }

    selected_segment_path = Path(str(
        source_manifest.get("selectedSegmentPath")
        or source_workspace / "input" / "selected_segment.mp4"
    )).expanduser()

    source_stage_ran = (
        parse_optional_bool(source_manifest.get("preReconstructionSourceValidationEnabled")) is True
        or str(source_manifest.get("sourcePrepReason") or "") == "pre_reconstruction_source_window_choice"
        or isinstance(source_manifest.get("sourceCutRanking"), dict)
        or isinstance(source_manifest.get("exactSourcePhaseValidation"), dict)
    )
    if source_stage_ran and expected_exercise_name is not None:
        source_exercise_name = str(source_manifest.get("exerciseName") or "")
        source_contract = source_manifest.get("exerciseMotionContract")
        if (
            normalize_exercise_name(source_exercise_name)
            != normalize_exercise_name(expected_exercise_name)
            or not exercise_motion_contract_prompt_identity_matches(
                source_contract if isinstance(source_contract, dict) else None,
                expected_contract,
            )
        ):
            return {
                "status": "needs_source_review",
                "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
                "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
                "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "reason": "source_selection_target_or_contract_mismatch",
            }
    if not required and not source_stage_ran:
        prep_reason = str(source_manifest.get("sourcePrepReason") or "").strip()
        explicit_raw_lineage = (
            explicitly_disabled
            and bool(prep_reason)
            and parse_optional_bool(source_manifest.get("preReconstructionSourceValidationEnabled")) is not True
            and source_manifest.get("sourceCutRanking") is None
            and source_manifest.get("exactSourcePhaseValidation") is None
        )
        if not explicit_raw_lineage:
            return {
                "status": "needs_source_review",
                "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
                "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
                "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "reason": "source_validation_disabled_without_explicit_raw_lineage",
            }
        segment_path = source_manifest.get("selectedSegmentPath")
        if not segment_path:
            return {
                "status": "needs_source_review",
                "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
                "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
                "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "reason": "explicit_raw_lineage_missing_selected_segment",
            }
        try:
            segment_sha = file_sha256(Path(str(segment_path)))
        except OSError:
            return {
                "status": "needs_source_review",
                "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
                "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
                "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "reason": "explicit_raw_lineage_selected_segment_missing",
            }
        return {
            "status": "not_required",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "sourceManifestPath": str(source_manifest_path.resolve()),
            "selectedSegmentSha256": segment_sha,
            "selectedSegmentPath": str(Path(str(segment_path)).resolve()),
            "sourcePrepReason": prep_reason,
            "explicitlyDisabled": True,
        }
    if not required and source_stage_ran:
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "reason": "source_validation_configuration_conflicts_with_source_lineage",
        }

    try:
        selected_segment_bytes = selected_segment_path.read_bytes()
        selected_segment_sha256 = hashlib.sha256(selected_segment_bytes).hexdigest()
    except OSError:
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "reason": "selected_source_segment_missing",
        }
    if source_manifest.get("selectedSegmentSha256") != selected_segment_sha256:
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "selected_segment_bytes_changed_since_source_selection",
        }

    if (
        parse_optional_int(source_manifest.get("sourceSelectionPolicyVersion"))
        != SOURCE_SELECTION_POLICY_VERSION
        or parse_optional_bool(source_manifest.get("preReconstructionSourceValidationEnabled")) is not True
        or str(source_manifest.get("sourcePrepReason") or "") != "pre_reconstruction_source_window_choice"
    ):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "source_selection_policy_or_lineage_stale",
        }
    if not cached_source_selection_matches_validation_mode(
        source_manifest_path,
        pre_reconstruction_source_validation=True,
        exercise_motion_contract_enabled=bool(
            source_manifest.get("exerciseMotionContractEnabled")
        ),
    ):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "source_selection_validation_evidence_stale_or_incomplete",
        }
    exact_validation = source_manifest.get("exactSourcePhaseValidation")
    exact_source_path = (
        Path(str(exact_validation.get("sourceVideoPath"))).expanduser()
        if isinstance(exact_validation, dict) and exact_validation.get("sourceVideoPath")
        else None
    )
    try:
        exact_source_sha256 = file_sha256(exact_source_path) if exact_source_path is not None else None
    except OSError:
        exact_source_sha256 = None
    if (
        exact_source_sha256 != selected_segment_sha256
        or not isinstance(exact_validation, dict)
        or exact_validation.get("sourceVideoSha256") != selected_segment_sha256
    ):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "exact_source_validation_not_bound_to_selected_segment_bytes",
        }

    if "connectedExactCutReview" in source_manifest:
        result = {
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "sourceManifestPath": str(source_manifest_path.resolve()),
            "selectedSegmentSha256": selected_segment_sha256,
            "selectedSegmentPath": str(selected_segment_path.resolve()),
        }
        try:
            proof = connected_exact_cut_clearance(
                source_manifest, selected_sha=selected_segment_sha256,
                contract=expected_contract or source_manifest["exerciseMotionContract"],
            )
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            return {**result, "status": "needs_source_review", "reason": str(error)}
        return {**result, "status": "cleared", "authority": "connected_exact_cut_review",
                "exerciseMotionContractSha256": exercise_motion_contract_prompt_sha256(
                    source_manifest["exerciseMotionContract"]),
                "sourceCutOriginalVideoSha256": proof["parentVideoSha256"],
                "connectedExactCutReviewEvidence": proof}

    ranking_manifest = source_manifest.get("sourceCutRanking")
    if not isinstance(ranking_manifest, dict):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "source_cut_review_missing",
        }
    source_ranking = ranking_from_manifest(ranking_manifest)
    ranking_payload = source_ranking.payload if isinstance(source_ranking.payload, dict) else {}
    ranking_contract = ranking_payload.get("exerciseMotionContract")
    ranking_contract_matches_expected = (
        expected_contract is None
        or (
            isinstance(ranking_contract, dict)
            and exercise_motion_contract_prompt_identity_matches(
                ranking_contract, expected_contract,
            )
        )
    )
    review_video_path_value = ranking_payload.get("sourceCutReviewVideoPath")
    review_video_sha256 = ranking_payload.get("sourceCutReviewVideoSha256")
    review_video_sha256_after = ranking_payload.get("sourceCutReviewVideoSha256After")
    original_video_path_value = ranking_payload.get("sourceCutOriginalVideoPath")
    original_video_sha256 = ranking_payload.get("sourceCutOriginalVideoSha256")
    original_video_sha256_after = ranking_payload.get("sourceCutOriginalVideoSha256After")
    expected_review_video_path = source_manifest.get("detectionSourceVideoPath")
    expected_original_video_path = source_manifest.get("sourceVideoPath")
    try:
        review_video_path = Path(str(review_video_path_value)).expanduser().resolve()
        original_video_path = Path(str(original_video_path_value)).expanduser().resolve()
        review_video_provenance_valid = (
            bool(expected_review_video_path)
            and bool(expected_original_video_path)
            and review_video_path == Path(str(expected_review_video_path)).expanduser().resolve()
            and original_video_path == Path(str(expected_original_video_path)).expanduser().resolve()
            and isinstance(review_video_sha256, str)
            and review_video_sha256 == review_video_sha256_after
            and file_sha256(review_video_path) == review_video_sha256
            and isinstance(original_video_sha256, str)
            and original_video_sha256 == original_video_sha256_after
            and file_sha256(original_video_path) == original_video_sha256
        )
    except (OSError, TypeError, ValueError):
        review_video_provenance_valid = False
    if not review_video_provenance_valid:
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": "source_scorecard_review_video_provenance_unbound",
        }
    selected_id = normalize_source_cut_candidate_id(ranking_payload.get("selectedCandidateId"))
    selected_span = source_manifest.get("selectedSpan")
    selected_start = parse_optional_float(selected_span.get("startSeconds")) if isinstance(selected_span, dict) else None
    selected_end = parse_optional_float(selected_span.get("endSeconds")) if isinstance(selected_span, dict) else None
    rows = [
        row for row in ranking_payload.get("sourceCutCandidates") or []
        if isinstance(row, dict)
    ]
    fallback_attempt = next((
        attempt for attempt in ranking_payload.get("sourceCutDeterministicConfirmationAttempts") or []
        if isinstance(attempt, dict)
        and attempt.get("parentWindowFallback") is True
        and normalize_source_cut_candidate_id(attempt.get("candidateId")) == selected_id
    ), None)
    if fallback_attempt is not None:
        rows.append({
            "candidateId": selected_id,
            "startSeconds": fallback_attempt.get("startSeconds"),
            "endSeconds": fallback_attempt.get("endSeconds"),
            "framePaths": [],
        })
    candidate = next((
        row for row in rows
        if normalize_source_cut_candidate_id(row.get("candidateId")) == selected_id
    ), None)
    scorecards = {
        normalize_source_cut_candidate_id(row.get("id")): row
        for row in ranking_payload.get("sourceCutScorecardCandidates") or []
        if isinstance(row, dict)
    }
    if isinstance(ranking_payload.get("selectedScorecard"), dict):
        scorecards.setdefault(selected_id, ranking_payload["selectedScorecard"])
    scorecard = scorecards.get(selected_id, {})
    candidate_start = parse_optional_float(candidate.get("startSeconds")) if candidate else None
    candidate_end = parse_optional_float(candidate.get("endSeconds")) if candidate else None
    selected_matches_candidate = (
        selected_start is not None and selected_end is not None
        and candidate_start is not None and candidate_end is not None
        and abs(selected_start - candidate_start) <= 0.05
        and abs(selected_end - candidate_end) <= 0.05
    )
    authorized_candidates = source_cut_deterministic_confirmation_candidates(source_ranking)
    authorized_by_id = {
        normalize_source_cut_candidate_id(row.get("candidateId")): row
        for row in authorized_candidates
        if normalize_source_cut_candidate_id(row.get("candidateId"))
    }
    positive_scorecard = (
        fallback_attempt is None
        and
        source_cut_ranking_has_vlm_approval(source_ranking)
        and scorecard.get("passed") is True
        and not scorecard.get("rejectionReasons")
        and selected_matches_candidate
        and selected_id in authorized_by_id
        and selected_id in source_cut_semantically_pose_confirmable_candidate_ids(scorecards)
    )
    exact_attempt = next((
        attempt for attempt in ranking_payload.get("sourceCutDeterministicConfirmationAttempts") or []
        if isinstance(attempt, dict)
        and normalize_source_cut_candidate_id(attempt.get("candidateId")) == selected_id
        and attempt.get("passed") is True
        and parse_optional_float(attempt.get("startSeconds")) is not None
        and parse_optional_float(attempt.get("endSeconds")) is not None
        and selected_start is not None and selected_end is not None
        and abs(float(attempt["startSeconds"]) - selected_start) <= 0.05
        and abs(float(attempt["endSeconds"]) - selected_end) <= 0.05
        and attempt.get("candidateVideoSha256") == selected_segment_sha256
    ), None)
    authorized_parent_id = normalize_source_cut_candidate_id(
        exact_attempt.get("authorizedParentCandidateId")
    ) if exact_attempt else ""
    authorized_parent = authorized_by_id.get(authorized_parent_id)
    authorized_parent_start = parse_optional_float(
        authorized_parent.get("startSeconds") if authorized_parent else None
    )
    authorized_parent_end = parse_optional_float(
        authorized_parent.get("endSeconds") if authorized_parent else None
    )
    stored_parent_start = parse_optional_float(
        exact_attempt.get("authorizedParentStartSeconds") if exact_attempt else None
    )
    stored_parent_end = parse_optional_float(
        exact_attempt.get("authorizedParentEndSeconds") if exact_attempt else None
    )
    review_candidate_id = authorized_parent_id if exact_attempt else selected_id
    review_candidate = authorized_parent if exact_attempt else candidate
    review_frame_inputs_current = (
        source_cut_review_frame_inputs_are_current(
            ranking_payload, review_candidate, review_candidate_id,
            contract=expected_contract or source_manifest.get('exerciseMotionContract'),
        )
        if review_candidate is not None else True
    )
    review_frame_evidence = next((
        row for row in ranking_payload.get("sourceCutReviewFrameInputs") or []
        if isinstance(row, dict)
        and normalize_source_cut_candidate_id(row.get("candidateId")) == review_candidate_id
    ), None)
    positive_scorecard = (
        fallback_attempt is None
        and
        positive_scorecard
        and review_frame_inputs_current
        and ranking_contract_matches_expected
    )
    parent_contains_selected = (
        authorized_parent is not None
        and authorized_parent_start is not None and authorized_parent_end is not None
        and selected_start is not None and selected_end is not None
        and authorized_parent_start <= selected_start + 0.05
        and authorized_parent_end >= selected_end - 0.05
        and stored_parent_start is not None and stored_parent_end is not None
        and abs(stored_parent_start - authorized_parent_start) <= 0.05
        and abs(stored_parent_end - authorized_parent_end) <= 0.05
    ) if exact_attempt else False
    semantic_pose_confirmable_ids = source_cut_semantically_pose_confirmable_candidate_ids(scorecards)
    confirmed_scorecard = (
        fallback_attempt is None
        and bool(exact_attempt)
        and parent_contains_selected
        and authorized_parent_id in semantic_pose_confirmable_ids
        and review_frame_inputs_current
        and ranking_contract_matches_expected
    )
    # A return extension owns clearance for its own reviewed tail even when the
    # retained parent review only covers the pre-extension interval. Re-bind the
    # child's retained receipt to the current cut, contract and parsed response.
    child_review_clearance: dict[str, Any] | None = None
    child_review_exercise_name = expected_exercise_name or source_manifest.get("exerciseName")
    child_review_contract = (
        expected_contract
        if isinstance(expected_contract, dict)
        else source_manifest.get("exerciseMotionContract")
    )
    if (
        not (positive_scorecard or confirmed_scorecard)
        and exact_attempt is not None
        and selected_id
        and child_review_exercise_name
        and isinstance(child_review_contract, dict)
    ):
        try:
            child_review_clearance = source_cut_child_semantic_review_clearance(
                exact_attempt,
                selected_candidate_id=selected_id,
                selected_start_seconds=selected_start,
                selected_end_seconds=selected_end,
                selected_segment_sha256=selected_segment_sha256,
                detection_source_video_path=review_video_path,
                expected_exercise_name=str(child_review_exercise_name),
                expected_contract=child_review_contract,
            )
        except SourceCutChildReviewClearanceError:
            child_review_clearance = None
    exact_cycle_clearance: dict[str, Any] | None = None
    cycle_receipt = (
        exact_attempt.get("exactWindowCycleAdjudication")
        if isinstance(exact_attempt, dict) else None
    )
    cycle_binding = cycle_receipt.get("binding") if isinstance(cycle_receipt, dict) else None
    if (
        not (positive_scorecard or confirmed_scorecard or child_review_clearance is not None)
        and isinstance(cycle_binding, dict)
        and isinstance(expected_contract, dict)
        and isinstance(scorecard, dict)
        and selected_matches_candidate
        and candidate is not None
        and exact_attempt is not None
        and exact_validation.get("validationPolicyVersion") == cycle_binding.get("exactPhasePolicyVersion")
    ):
        try:
            from .source_review_authority import exact_window_cycle_adjudication_clearance
            from .source_evidence import POLICY_VERSION as SOURCE_EVIDENCE_POLICY_VERSION
            review_duration = _exact_cycle_review_duration(
                selected_segment_path, float(candidate_start), float(candidate_end),
            )
            checkpoint = Path(str(cycle_receipt.get("checkpoint"))).resolve()
            cache_root = (source_workspace / "source-review-cache").resolve()
            checkpoint.relative_to(cache_root)
            expected_cycle_binding = {
                "candidateId": selected_id,
                "sourceVideoSha256": selected_segment_sha256,
                "sourceIntervalSeconds": [0.0, review_duration],
                "candidateWindowSourceSeconds": [candidate_start, candidate_end],
                "contractIdentitySha256": exercise_motion_contract_prompt_sha256(expected_contract),
                "contractPolicyVersion": expected_contract.get("contractPolicyVersion"),
                "exactPhaseReceiptSha256": exact_phase_authority_sha256(exact_validation),
                "exactPhasePolicyVersion": exact_validation.get("validationPolicyVersion"),
                "exactPhasePassed": exact_source_validation_effectively_passed(exact_validation),
                "sourceEvidencePolicyVersion": SOURCE_EVIDENCE_POLICY_VERSION,
                "sourceReferenceReviewContextSha256": cycle_binding.get("sourceReferenceReviewContextSha256"),
                "sourceReviewCacheKey": cycle_binding.get("sourceReviewCacheKey"),
            }
            exact_cycle_clearance = exact_window_cycle_adjudication_clearance(
                cycle_receipt,
                checkpoint=checkpoint,
                current_cache_key=str(cycle_binding.get("sourceReviewCacheKey") or ""),
                expected_binding=expected_cycle_binding,
                current_scorecard=scorecard,
                exercise_motion_contract=expected_contract,
                equipment_requirements=two_scale_equipment_role_requirements(
                    str(expected_exercise_name or source_manifest.get("exerciseName") or ""),
                    expected_contract,
                ),
            )
            if exact_cycle_clearance.get("passed") is not True:
                exact_cycle_clearance = None
        except (OSError, RuntimeError, TypeError, ValueError):
            exact_cycle_clearance = None
    if not selected_id or not (
        positive_scorecard or confirmed_scorecard or child_review_clearance is not None
        or exact_cycle_clearance is not None
    ):
        return {
            "status": "needs_source_review",
            "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
            "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
            "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "selectedSegmentSha256": selected_segment_sha256,
            "reason": (
                "source_cut_review_frame_inputs_unbound"
                if not review_frame_inputs_current
                else "source_cut_ranking_contract_mismatch_or_missing"
                if not ranking_contract_matches_expected
                else "selected_interval_lacks_current_semantic_clearance"
            ),
        }
    return {
        "status": "cleared",
        "sourceSelectionPolicyVersion": SOURCE_SELECTION_POLICY_VERSION,
        "sourceSelectionClearancePolicyVersion": SOURCE_SELECTION_CLEARANCE_POLICY_VERSION,
        "sourceManifestSha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "sourceManifestPath": str(source_manifest_path.resolve()),
        "selectedSegmentSha256": selected_segment_sha256,
        "selectedSegmentPath": str(selected_segment_path.resolve()),
        "sourceCutReviewVideoPath": str(review_video_path),
        "sourceCutReviewVideoSha256": review_video_sha256,
        "sourceCutOriginalVideoPath": str(original_video_path),
        "sourceCutOriginalVideoSha256": original_video_sha256,
        "sourceCutReviewFrameEvidence": review_frame_evidence,
        "sourceCutReviewFrameEvidenceSha256": hashlib.sha256(json.dumps(
            review_frame_evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        ).encode("utf-8")).hexdigest(),
        **({'sourcePairReviewInputEvidence': ranking_payload['sourceCutPairedActionReview'],
            'sourcePairReviewInputEvidenceSha256': hashlib.sha256(json.dumps(
                ranking_payload['sourceCutPairedActionReview'], sort_keys=True,
                separators=(",", ":"), ensure_ascii=False).encode('utf-8')).hexdigest()}
           if (ranking_payload.get('sourceCutPairedActionReview') or {}).get('passed') is True else {}),
        "selectedSpan": {"startSeconds": selected_start, "endSeconds": selected_end},
        "reviewedExerciseName": (
            str(source_manifest.get("exerciseName") or "")
            if expected_exercise_name is not None else None
        ),
        "exerciseMotionContractSha256": (
            exercise_motion_contract_prompt_sha256(source_manifest.get("exerciseMotionContract"))
            if expected_exercise_name is not None else None
        ),
        "authorizedCandidateId": (
            selected_id if child_review_clearance is not None
            else authorized_parent_id if confirmed_scorecard else selected_id
        ),
        "confirmedCandidateId": (
            selected_id
            if (confirmed_scorecard or child_review_clearance is not None) else None
        ),
        **({
            "sourceCutChildSemanticReviewEvidence": child_review_clearance,
            "sourceCutChildSemanticReviewEvidenceSha256": hashlib.sha256(
                canonical_json_text(child_review_clearance).encode("utf-8")
            ).hexdigest(),
        } if child_review_clearance is not None else {}),
        **({
            "sourceCutExactWindowCycleAdjudicationEvidence": exact_cycle_clearance,
            "sourceCutExactWindowCycleAdjudicationEvidenceSha256": hashlib.sha256(
                canonical_json_text(exact_cycle_clearance).encode("utf-8")
            ).hexdigest(),
        } if exact_cycle_clearance is not None else {}),
        "authority": (
            "exact_child_semantic_review"
            if child_review_clearance is not None
            else "exact_window_cycle_adjudication" if exact_cycle_clearance is not None
            else "exact_pose_confirmation" if confirmed_scorecard else "source_scorecard_pass"
        ),
    }


def exact_source_phase_failure_is_resolved(phase_metrics: dict[str, Any]) -> bool:
    if not bool(phase_metrics.get("required")) or bool(phase_metrics.get("passed", True)):
        return False
    state = source_window_completeness_state(
        {"candidateFullRepetitionPhaseCompletenessMetrics": phase_metrics}
    )
    return state == "partial"


def phase_metrics_have_resolved_multiple_cycles(phase_metrics: dict[str, Any]) -> bool:
    return (
        bool(phase_metrics.get("required"))
        and bool(phase_metrics.get("hasCompleteMajorCycle"))
        and phase_metrics.get("hasSingleMajorCycle") is False
        and phase_metrics.get('memberPhaseChecksPassed') is not True
    )


def phase_metrics_have_resolved_partial_cycle(phase_metrics: dict[str, Any]) -> bool:
    signal = phase_metrics.get("phaseSignalEvidence")
    return bool(
        exact_source_phase_failure_is_resolved(phase_metrics)
        and isinstance(signal, dict) and signal.get("resolved") is True
    )


def phase_metrics_support_bounded_boundary_repair(phase_metrics: dict[str, Any]) -> bool:
    """Allow exact confirmation to repair a resolved one-way partial cut."""
    if not isinstance(phase_metrics, dict) or phase_metrics.get("passed") is not False:
        return False
    if str(phase_metrics.get("reason") or "").lower() not in {
        "one_way_partial_repetition_phase",
        "source_pose_one_way_partial_repetition_phase",
        "no_complete_repetition_cycle",
        "source_pose_no_complete_repetition_cycle",
    }:
        return False
    signal = phase_metrics.get("phaseSignalEvidence")
    spec = phase_metrics.get("observableMotionSpec")
    spec = spec if isinstance(spec, dict) else {}
    return bool(
        phase_metrics.get("required") is True
        and isinstance(signal, dict)
        and signal.get("resolved") is True
        and (
            phase_metrics.get("requiresReturn") is True
            or spec.get("requiresReturnToStart") is True
            or spec.get("mustShowFullCycle") is True
        )
        and None not in {
            parse_optional_float(phase_metrics.get("startValue")),
            parse_optional_float(phase_metrics.get("endValue")),
            parse_optional_float(phase_metrics.get("minValue")),
            parse_optional_float(phase_metrics.get("maxValue")),
        }
        and float(phase_metrics.get("maxValue")) > float(phase_metrics.get("minValue"))
    )


def two_scale_accessory_role(accessory: dict[str, Any]) -> str:
    capabilities = {
        str(value).strip().upper() for value in accessory.get("capabilities", [])
        if str(value).strip()
    } if isinstance(accessory.get("capabilities"), list) else set()
    if "RACKED_BAR_SUPPORT" in capabilities:
        return "setup_fixture"
    if capabilities.intersection({"BENCH", "FLAT_BENCH", "INCLINE_BENCH", "ADJUSTABLE_BENCH"}):
        return "support_surface"
    return "unknown_required_equipment"


def two_scale_required_equipment_names(
    exercise_name: str,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> list[str]:
    lowered = exercise_name.casefold()
    required: list[str] = []
    for equipment in (
        "barbell",
        "dumbbell",
        "kettlebell",
        "cable",
        "ab wheel",
        "resistance band",
        "bench",
        "box",
    ):
        if equipment in lowered:
            required.append(equipment)
    if re.search(r"\brings?\b", lowered):
        required.append("rings")
    context = (
        exercise_motion_contract.get("motionContext")
        if isinstance(exercise_motion_contract, dict)
        and isinstance(exercise_motion_contract.get("motionContext"), dict)
        else {}
    )
    primary = context.get("primaryEquipment")
    if isinstance(primary, dict):
        name = two_scale_authoritative_equipment_name(primary)
        if name:
            required.append(name)
    accessories = context.get("requiredAccessories")
    if isinstance(accessories, list):
        for accessory in accessories:
            if not isinstance(accessory, dict):
                continue
            if two_scale_accessory_role(accessory) == "setup_fixture":
                continue
            name = str(accessory.get("name") or accessory.get("type") or "").strip()
            if name:
                required.append(name)
    normalized: list[str] = []
    for name in required:
        value = normalize_observed_equipment_name(name)
        if value and value != "none" and value not in normalized:
            normalized.append(value)
    return normalized


_TWO_SCALE_CANONICAL_EQUIPMENT_TYPES = {
    "barbell", "dumbbell", "kettlebell", "cable", "ab wheel", "resistance band",
    "bench", "box", "rings",
}


def two_scale_authoritative_equipment_name(record: dict[str, Any]) -> str:
    """Prefer a recognized inventory type over its display label."""
    normalized_type = normalize_observed_equipment_name(record.get("type"))
    if normalized_type in _TWO_SCALE_CANONICAL_EQUIPMENT_TYPES:
        return normalized_type
    return str(record.get("name") or record.get("type") or "").strip()


def two_scale_equipment_role_requirements(
    exercise_name: str,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Use authoritative equipment roles within the movement-only interval."""
    context = (
        exercise_motion_contract.get("motionContext")
        if isinstance(exercise_motion_contract, dict)
        and isinstance(exercise_motion_contract.get("motionContext"), dict)
        else {}
    )
    requirements: list[dict[str, Any]] = []
    authoritative_names: set[str] = set()

    def add(record: Any, role: str, *, canonical_type: bool = False) -> None:
        if not isinstance(record, dict):
            return
        name = str(record.get("name") or record.get("type") or "").strip()
        normalized = normalize_observed_equipment_name(name)
        if not normalized or normalized == "none":
            return
        normalized_type = normalize_observed_equipment_name(record.get("type"))
        if canonical_type and normalized_type in _TWO_SCALE_CANONICAL_EQUIPMENT_TYPES:
            normalized = normalized_type
        authoritative_names.add(normalized)
        if normalized_type and normalized_type != "none":
            authoritative_names.add(normalized_type)
        key = (normalized, role)
        if not any((item["normalizedName"], item["role"]) == key for item in requirements):
            requirement: dict[str, Any] = {"name": name, "normalizedName": normalized, "role": role}
            if role == "active_implement" and str(record.get("type") or "").strip().upper() == "DUMBBELLS":
                requirement["minimumObjectCount"] = 2
            requirements.append(requirement)

    primary = context.get("primaryEquipment")
    if isinstance(primary, dict):
        add(primary, "active_implement", canonical_type=True)

    accessories = context.get("requiredAccessories")
    if isinstance(accessories, list):
        for accessory in accessories:
            if not isinstance(accessory, dict):
                continue
            role = two_scale_accessory_role(accessory)
            if role != "setup_fixture":
                add(accessory, role)

    # Preserve target-name equipment requirements when the authoritative
    # library context has not supplied an equivalent record.
    for name in two_scale_required_equipment_names(exercise_name, exercise_motion_contract):
        if name not in authoritative_names:
            # A target-name qualifier can require equipment, but it does not
            # establish whether that item is an implement, support surface, or
            # setup fixture. Keep the requirement strict until structured
            # equipment context supplies the role.
            requirements.append({
                "name": name,
                "normalizedName": name,
                "role": "unknown_required_equipment",
            })
            authoritative_names.add(name)
    return requirements


def two_scale_equipment_role_policy(
    exercise_name: str,
    exercise_motion_contract: dict[str, Any] | None = None,
) -> str:
    """Describe required equipment evidence without flattening setup/support roles."""
    requirements = two_scale_equipment_role_requirements(exercise_name, exercise_motion_contract)
    if not requirements:
        return "No named equipment requirement."
    descriptions = {
        "active_implement": (
            "active implement: exact item must be visibly held, worn, attached, or connected to the performer "
            "throughout the exercise action"
        ),
        "support_surface": (
            "required body-support surface: visibly supports the body during the relevant action phase; a box and "
            "bench may satisfy this support-surface role when the visible contact and mechanics are equivalent"
        ),
        "unknown_required_equipment": (
            "required equipment with unspecified role: require clear visible evidence of its role and appropriate use; "
            "if the relationship cannot be established, classify equipment evidence as unclear"
        ),
    }
    lines = [
        f"{item['name']}: {descriptions[item['role']]}"
        + (
            f"; target-blind full-resolution equipment detail must clearly count at least "
            f"{item['minimumObjectCount']} distinct items"
            if item.get("minimumObjectCount", 1) > 1
            else ""
        )
        for item in requirements
    ]
    return (
        "Every listed equipment role is mandatory. Judge each by its stated role, not by continuous contact alone. "
        "Only when all listed role conditions are visibly established is the combined equipment status engaged; "
        "any clearly absent condition is absent, and any unverified role is unclear.\n"
        + "\n".join(f"- {line}" for line in lines)
    )


def normalize_observed_equipment_name(value: Any) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().casefold()).strip()
    aliases = {
        "fixed bar": "pull up station",
        "fixed support bar": "pull up station",
        "fixed bar station": "pull up station",
        "pull up bar": "pull up station",
        "pullup bar": "pull up station",
        "chin up bar": "pull up station",
        "chinup bar": "pull up station",
        "pull up station": "pull up station",
        "pullup station": "pull up station",
        "chin up station": "pull up station",
        "chinup station": "pull up station",
        "bar": "barbell",
        "olympic bar": "barbell",
        "dumbbells": "dumbbell",
        "kettlebells": "kettlebell",
        "cable machine": "cable",
        "cable machine handle": "cable",
        "cable handle": "cable",
        "wheel": "ab wheel",
        "ab roller": "ab wheel",
        "resistance bands": "resistance band",
        "exercise bench": "bench",
        "adjustable bench": "bench",
        "plyometric box": "box",
        "plyo box": "box",
        "gymnastic rings": "rings",
        "gymnastics rings": "rings",
        "no equipment": "none",
        "bodyweight": "none",
    }
    return aliases.get(normalized, normalized)


def source_pose_support_contract_fingerprint(
    exercise_motion_contract: dict[str, Any] | None,
) -> str | None:
    if not isinstance(exercise_motion_contract, dict):
        return None
    topology = exercise_motion_contract.get("movementTopology")
    relevant = {
        "groundContactMode": exercise_motion_contract.get("groundContactMode"),
        "completionMode": exercise_motion_contract.get("completionMode"),
        "validStartState": exercise_motion_contract.get("validStartState"),
        "validEndState": exercise_motion_contract.get("validEndState"),
        "movementTopology": topology,
    }
    requirements = exercise_motion_contract.get("bodySupportRequirements")
    if isinstance(requirements, dict) and (requirements.get("required") or requirements.get("prohibited")):
        relevant["bodySupportRequirements"] = requirements
    payload = json.dumps(relevant, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def body_support_contract_evidence_status(
    exercise_motion_contract: dict[str, Any] | None,
    source_foot_support_evidence: dict[str, Any] | None,
    *, source_pose: dict[str, Any] | None = None,
    selected_video_path: str | Path | None = None,
) -> dict[str, Any]:
    """Require exact-source observed contacts to satisfy typed target support intent."""
    requirements = (exercise_motion_contract or {}).get("bodySupportRequirements")
    if not isinstance(requirements, dict) or not (
        requirements.get("required") or requirements.get("prohibited")
    ):
        return {"status": "not_required", "failures": []}
    legacy_regions = {"foot", "ankle", "knee", "hand", "pelvis", "upper_back", "head"}
    evidence = source_foot_support_evidence or {}
    regional_reviews = ((evidence.get("bodySurfaceContactEvidence") or {}).get("reviews") or [])
    upper_back_has_region_review = any(
        isinstance(review, dict)
        and isinstance(review.get("requirement"), dict)
        and review["requirement"].get("region") == "upper_back"
        for review in regional_reviews
    )
    has_legacy_requirements = any(
        isinstance(item, dict) and item.get("region") in legacy_regions
        and not (item.get("region") == "upper_back" and upper_back_has_region_review)
        for disposition in ("required", "prohibited")
        for item in requirements.get(disposition, [])
    )
    from .body_support_observation import (
        _has_timed_direct_contact, _has_timed_regional_direct_contact, observed_body_support_contacts,
    )
    from .support_answers import validated_body_support_answer, validated_body_support_contact_timeline

    observed = evidence.get("bodySupportObservation")
    answer = validated_body_support_answer(observed)
    if (has_legacy_requirements and (answer is None
            or not isinstance(observed, dict)
            or str(observed.get("sourceVideoSha256") or "").casefold()
            != str(evidence.get("sourceVideoSha256") or "").casefold())):
        return {"status": "insufficient_evidence", "failures": ["exact_source_support_observation_unavailable"]}
    timeline = validated_body_support_contact_timeline(
        observed, expected_video_sha256=str(evidence.get("sourceVideoSha256") or ""),
    ) or []
    corroborated_contacts = observed_body_support_contacts(observed)

    pending_inference_by_failure: dict[str, dict[str, Any]] = {}

    def generic_region_result(requirement: dict[str, Any], disposition: str) -> bool | None:
        """Check complete source-only region evidence; never substitute geometry approval."""
        regional = evidence.get("bodySurfaceContactEvidence")
        video_sha = str(evidence.get("sourceVideoSha256") or "").casefold()
        if (not isinstance(regional, dict)
                or str(regional.get("sourceVideoSha256") or "").casefold() != video_sha
                or source_pose is None or not video_sha
                or selected_video_path is None):
            return None
        source_pose_reference_path = regional.get("sourcePoseReferencePath")
        source_pose_reference_sha256 = regional.get("sourcePoseReferenceSha256")
        if (source_pose_reference_path is None) != (source_pose_reference_sha256 is None):
            return None
        from .body_surface_evidence import verify_body_surface_contact_evidence
        expected_surface = requirement.get("surface", "any")
        expected_mode = requirement.get("contactMode", "stationary")
        declared_side = requirement["side"]
        sides = ["left", "right"] if declared_side in {"both", "either"} else [declared_side]
        review_map: dict[str, dict[str, Any]] = {}
        for review in regional.get("reviews") or []:
            if not isinstance(review, dict) or not isinstance(review.get("requirement"), dict):
                continue
            request = review["requirement"]
            if (request.get("disposition") == disposition
                    and request.get("region") == requirement["region"]
                    and request.get("declaredSide") == declared_side
                    and request.get("surface") == expected_surface
                    and request.get("contactMode") == expected_mode
                    and request.get("side") in sides):
                review_map[request["side"]] = review
        per_side: dict[str, list[str] | None] = {}
        video_path = Path(selected_video_path).expanduser().resolve()
        if not video_path.is_file():
            return None
        for side in sides:
            review = review_map.get(side)
            record = review.get("record") if isinstance(review, dict) else None
            if (not isinstance(record, dict)
                    or record.get("bodyRegion") != {"name": requirement["region"], "side": side}
                    or record.get("contactMode") != expected_mode):
                per_side[side] = None
                continue
            source_rows = ((record.get("sourceEvidence") or {}).get("observations") or [])
            if (not source_rows
                    or any(row.get("surfaceId") != expected_surface for row in source_rows)):
                per_side[side] = None
                continue
            try:
                verified = verify_body_surface_contact_evidence(
                    record, video_path, source_pose,
                    review_receipt_path=review.get("receiptPath"),
                    review_receipt_sha256=review.get("receiptSha256"),
                    source_pose_reference_path=source_pose_reference_path,
                    source_pose_reference_sha256=source_pose_reference_sha256,
                )
            except (OSError, ValueError, TypeError):
                per_side[side] = None
                continue
            samples = verified.get("samples") or []
            coverage = verified.get("coverage") or {}
            if (coverage.get("allCanonicalPoseFramesObserved") is not True
                    or len(samples) != coverage.get("canonicalPoseFrameCount")
                    or not samples):
                per_side[side] = None
                continue
            per_side[side] = [row["contactState"] if row.get("visible") is True
                              else "unknown" for row in samples]
        if any(states is None for states in per_side.values()):
            return None
        states_by_frame = list(zip(*(per_side[side] or [] for side in sides)))
        if not states_by_frame or any(len(frame_states) != len(sides) for frame_states in states_by_frame):
            return None
        if disposition == "required":
            meets = [
                (any(state == "direct_contact" for state in frame_states)
                 if declared_side == "either"
                 else all(state == "direct_contact" for state in frame_states))
                for frame_states in states_by_frame
            ]
            if all(meets):
                return True
            if any(state == "no_contact" for frame_states in states_by_frame for state in frame_states):
                return False
            if any(state == "unknown" for frame_states in states_by_frame for state in frame_states):
                failure = f"required_{requirement['region']}_{declared_side}_support_unobserved"
                pending_inference_by_failure[failure] = {
                    "requirement": dict(requirement),
                    "sourceVideoSha256": video_sha,
                    "sourcePoseReferenceSha256": source_pose_reference_sha256,
                    "reviewContactIds": sorted(
                        str(review.get("contactId") or (review.get("record") or {}).get("contactId") or "")
                        for review in review_map.values()
                        if review.get("contactId") or (review.get("record") or {}).get("contactId")
                    ),
                    # Preserve raw classifications in the review record, but
                    # hidden interfaces are unknown at the inference boundary.
                    "observedStates": sorted({state for states in per_side.values()
                                              for state in (states or [])}),
                    "sourceApproval": False,
                    "geometryApproval": False,
                }
                return None
            return None
        if any(state == "direct_contact" for frame_states in states_by_frame for state in frame_states):
            return False
        if all(all(state == "no_contact" for state in frame_states) for frame_states in states_by_frame):
            return True
        return None

    def contact(region: str, side: str) -> tuple[str | None, str | None]:
        if region == "foot":
            state = answer.get(f"{side}Foot")
            surface = answer.get(f"{side}FootSurface")
            if state in (None, "unknown"):
                for row in timeline:
                    if row.get("side") != side or row.get("landmark", "foot") != "foot":
                        continue
                    contact_state = row.get("contactState")
                    if contact_state in {"full_sole", "forefoot"}:
                        state = "stationary_full_sole" if contact_state == "full_sole" else "stationary_forefoot"
                        surface = row.get("surface")
                        break
            return state, surface

        region_name = {"upper_back": "upperBack"}.get(region, region)
        if region in {"hand", "ankle", "knee"}:
            field = f"{side}{region.title()}"
            state = answer.get(field)
            surface = answer.get(f"{field}ContactSurface")
            anchor = "wrist" if region == "hand" else region
            anchors = {f"{side}_{anchor}"}
        else:
            state = answer.get(region_name)
            surface = answer.get(f"{region_name}ContactSurface")
            anchors = ({"left_shoulder", "right_shoulder"} if region == "upper_back"
                       else {region} if region in {"pelvis", "head"} else set())

        if state == "stationary_support":
            if region == "upper_back":
                regional_rows = [row for row in timeline if row.get("landmark") == "region"
                                 and row.get("contactRegion") == "upper_back"
                                 and row.get("side") == "center"]
                if regional_rows:
                    if _has_timed_regional_direct_contact(
                            observed, "upper_back", surface, source_pose):
                        return state, surface
                    if any(row.get("contactState") in {"direct_contact", "no_contact"}
                           and row.get("visible") is True for row in regional_rows):
                        return None, None
                if not all(
                        _has_timed_direct_contact(observed, joint, surface,
                                                  require_stationary=False)
                        for joint in anchors
                ) and not anchors.issubset(corroborated_contacts):
                    # Existing exact point observations remain a backward-compatible proof.
                    return None, None
            elif not anchors or not anchors.issubset(corroborated_contacts):
                return None, None
        elif anchors and any(
            row.get("jointName") in anchors and row.get("contactState") == "direct_contact"
            and row.get("visible") is True for row in timeline
        ):
            # A coarse negative that conflicts with any exact-source contact
            # cannot prove absence, even if the fine sample is sparse.
            return None, None
        return state, surface

    failures: list[str] = []
    insufficient = False
    for disposition in ("required", "prohibited"):
        for item in requirements.get(disposition, []):
            region, side = item["region"], item["side"]
            if region not in legacy_regions or (
                region == "upper_back" and upper_back_has_region_review
            ):
                result = generic_region_result(item, disposition)
                if result is True:
                    continue
                if result is None:
                    insufficient = True
                    failures.append(f"{disposition}_{region}_{side}_support_unobserved")
                elif disposition == "required":
                    failures.append(f"required_{region}_{side}_support_missing")
                else:
                    failures.append(f"prohibited_{region}_{side}_support_observed")
                continue
            sides = ["left", "right"] if side in {"both", "either"} else [side]
            expected_surface = item.get("surface", "any")
            observations = [contact(region, current_side) for current_side in sides]

            def supported(observation: tuple[str | None, str | None]) -> bool | None:
                state, surface = observation
                if state in (None, "unknown"):
                    return None
                is_support = state == "stationary_support" or state in {
                    "stationary_full_sole", "stationary_forefoot", "supported_dorsum",
                }
                if not is_support:
                    return False
                if expected_surface == "any":
                    return True
                if expected_surface == "external_anchor":
                    if surface in (None, "unknown"):
                        return None
                    return surface in {"fixed_bar", "other"}
                if surface in (None, "unknown"):
                    return None
                if expected_surface in {"floor", "ground"}:
                    return surface in {"floor", "ground"}
                if surface == "raised_surface" and expected_surface not in {"raised_surface"}:
                    return None
                return surface == expected_surface

            results = [supported(value) for value in observations]
            if disposition == "required":
                matches = any(value is True for value in results) if side == "either" else all(value is True for value in results)
                if region != "foot" and not matches:
                    regional_result = generic_region_result(item, disposition)
                    if regional_result is True:
                        continue
                    if regional_result is False:
                        failures.append(f"required_{region}_{side}_support_missing")
                        continue
                if not matches:
                    if any(value is None for value in results):
                        insufficient = True
                        failures.append(f"required_{region}_{side}_support_unobserved")
                    else:
                        failures.append(f"required_{region}_{side}_support_missing")
            elif any(value is True for value in results):
                failures.append(f"prohibited_{region}_{side}_support_observed")
            elif any(value is None for value in results):
                insufficient = True
                failures.append(f"prohibited_{region}_{side}_support_unobserved")

    if failures:
        result = {"status": "insufficient_evidence" if insufficient else "contradicted", "failures": failures}
        pending = [pending_inference_by_failure[failure] for failure in dict.fromkeys(failures)
                   if failure in pending_inference_by_failure]
        if (result["status"] == "insufficient_evidence" and pending
                and len(pending) == len(set(failures))):
            result["pendingInferenceRequirements"] = pending
        return result
    return {"status": "passed", "failures": []}


def bind_cached_pose_association_to_verified_clock(
    *,
    source_pose_payload: dict[str, Any],
    source_video_path: Path,
    source_video_sha256: str,
) -> tuple[dict[str, Any], str] | None:
    """Re-run the association owner over retained raw detections and bind its output to PTS."""
    from .source_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video
    clock_path = source_frame_clock_path_for_video(source_video_path)
    if not clock_path.is_file():
        return None
    try:
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=source_video_path)
    except (OSError, ValueError, TypeError):
        return None
    source_digest = str(clock.get("outputVideoSha256") or "").casefold()
    if source_digest != source_video_sha256.casefold():
        return None
    frames = clock.get("frames")
    pts = (clock.get("outputPtsVerification") or {})
    pts_times = pts.get("timestampsSec")
    time_base = parse_optional_float(pts.get("timeBaseSec"))
    if (not isinstance(frames, list) or not isinstance(pts_times, list)
            or len(frames) != len(pts_times) or time_base is None or time_base <= 0):
        return None
    clock_digest = hashlib.sha256(
        json.dumps(clock, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    pts_origin = parse_optional_float(pts_times[0])
    pose_origin = parse_optional_float(source_pose_payload.get("sourceTimeOriginSec")) or 0.0
    if pts_origin is None or not math.isfinite(pts_origin) or not math.isfinite(pose_origin):
        return None
    clock_by_time: list[tuple[float, int, dict[str, Any], int]] = []
    for ordinal, (mapping, pts_time) in enumerate(zip(frames, pts_times)):
        if not isinstance(mapping, dict):
            return None
        decoded_pts = parse_optional_float(pts_time)
        mapped_time = decoded_pts - pts_origin if decoded_pts is not None else None
        if mapped_time is None or decoded_pts is None or not math.isfinite(decoded_pts):
            return None
        ticks = round(decoded_pts / time_base)
        if abs(ticks * time_base - decoded_pts) > 0.51 * time_base + 1e-9:
            return None
        clock_by_time.append((mapped_time, ordinal, mapping, ticks))
    pose_frames = source_pose_payload.get("frames")
    if not isinstance(pose_frames, list) or not pose_frames:
        return None
    raw_frames = []
    bindings = []
    used_ordinals: set[int] = set()
    for frame in pose_frames:
        if not isinstance(frame, dict):
            return None
        source_time = parse_optional_float(frame.get("sourceTimeSec"))
        matches = ([row for row in clock_by_time
                    if abs(row[0] - (source_time - pose_origin)) <= 1e-6]
                   if source_time is not None else [])
        mapped = matches[0] if len(matches) == 1 else None
        detector_joints = frame.get("detectorJoints")
        detector_confidence = frame.get("detectorJointConfidence")
        if (mapped is None or not isinstance(detector_joints, dict)
                or not isinstance(detector_confidence, dict)):
            return None
        _, ordinal, mapping, ticks = mapped
        if ordinal in used_ordinals or (bindings and ordinal <= bindings[-1][0]):
            return None
        used_ordinals.add(ordinal)
        decoded_pts_time = ticks * time_base
        if abs((decoded_pts_time - pts_origin) - (source_time - pose_origin)) > 1e-6:
            return None
        pts_time = decoded_pts_time
        raw_frames.append({
            "sourceTimeSec": source_time,
            "joints": detector_joints,
            "jointConfidence": detector_confidence,
        })
        bindings.append((ordinal, mapping, ticks, pts_time))
    from .source_pose_association import associate_source_pose_frames
    associated = associate_source_pose_frames(raw_frames)
    for frame, owner_frame, binding in zip(pose_frames, associated, bindings):
        ordinal, mapping, ticks, pts_time = binding
        frame["sourceVideoSha256"] = source_digest
        frame["sourceFrameClockSha256"] = clock_digest
        frame["sourceFrameOrdinal"] = ordinal
        frame["sourceParentFrameIndex"] = mapping.get("sourceFrameIndex")
        frame["sourcePtsTicks"] = ticks
        frame["sourcePtsTimeBaseSec"] = time_base
        frame["sourcePtsTimeSec"] = pts_time
        frame["sourcePtsOriginSec"] = pts_origin
        frame["sourceTimeOriginSec"] = source_pose_payload.get("sourceTimeOriginSec")
        frame["sourcePoseSampleIntervalSeconds"] = source_pose_payload.get(
            "sourcePoseSampleIntervalSeconds")
        pairs = {}
        for suffix, audit in (owner_frame.get("bilateralAssociation") or {}).get("pairs", {}).items():
            contributor_names = (f"left_{suffix}", f"right_{suffix}")
            joints = frame["detectorJoints"]
            confidence = frame["detectorJointConfidence"]
            pair_receipt = {
                "owner": "source_pose_association",
                "status": audit.get("status"),
                "sameExposureRawContributors": list(contributor_names),
                "rawContributorPoints": {
                    name: copy.deepcopy(joints.get(name)) for name in contributor_names
                },
                "rawContributorConfidence": {
                    name: confidence.get(name) for name in contributor_names
                },
                "sourceVideoSha256": source_digest,
                "sourceFrameClockSha256": clock_digest,
                "sourceFrameOrdinal": ordinal,
                "sourceParentFrameIndex": mapping.get("sourceFrameIndex"),
                "sourcePtsTicks": ticks,
                "sourcePtsTimeBaseSec": time_base,
                "sourcePtsOriginSec": pts_origin,
                "sourceTimeSec": frame.get("sourceTimeSec"),
            }
            if audit.get("status") == "unknown":
                pair_receipt["reason"] = "side_identity_abstained"
            pairs[suffix] = pair_receipt
        frame["bilateralAssociation"] = {
            "policy": "isolated-bilateral-continuity-v1",
            "pairs": pairs,
        }
        frame["_verifiedSourcePoseAssociationAuthority"] = _SOURCE_PHASE_ASSOCIATION_AUTHORITY
        # The canonical side-only abstention is derived from the owner's actual
        # output, not from claims in the cached pose payload.
        canonical_joints = frame.setdefault("joints", {})
        canonical_confidence = frame.setdefault("jointConfidence", {})
        associated_joints = owner_frame.get("joints", {})
        associated_confidence = owner_frame.get("jointConfidence", {})
        for suffix in pairs:
            for name in (f"left_{suffix}", f"right_{suffix}"):
                if name in associated_joints:
                    canonical_joints[name] = associated_joints[name]
                    canonical_confidence[name] = associated_confidence[name]
                else:
                    canonical_joints.pop(name, None)
                    canonical_confidence.pop(name, None)
    source_pose_payload["sourceVideoSha256"] = source_digest
    source_pose_payload["sourceFrameClockSha256"] = clock_digest
    source_pose_payload["sourceFrameClockEvidence"] = {
        "verified": True,
        "sourceVideoSha256": source_digest,
        "clockSha256": clock_digest,
        # Preserve the independently verified exposure grid even when the
        # detector has no pose for one of its frames. This is clock evidence,
        # not a claim that those missing poses were observed.
        "exposures": [
            {"ordinal": ordinal, "sourceTimeSec": time + pose_origin,
             "ptsTicks": ticks, "sourceParentFrameIndex": mapping.get("sourceFrameIndex")}
            for time, ordinal, mapping, ticks in clock_by_time
        ],
        "timeBaseSec": time_base,
        "ptsOriginSec": pts_origin,
        "poseTimeOriginSec": pose_origin,
    }
    return source_pose_payload, clock_digest


def source_pose_reference_from_phase_metrics(
    metrics: dict[str, Any] | None,
    *,
    source_video_path: Path | None = None,
) -> dict[str, Any] | None:
    if not isinstance(metrics, dict):
        return None
    video_path = source_video_path
    if video_path is None:
        value = metrics.get("sourceVideoPath")
        video_path = Path(str(value)).expanduser() if value else None
    embedded = metrics.get("_sourcePoseReference")
    if isinstance(embedded, dict):
        reference_path_value = metrics.get("sourcePoseReferencePath")
        if reference_path_value:
            return load_verified_source_pose_reference(
                Path(str(reference_path_value)).expanduser().resolve(),
                video_path,
            )
        expected_hash = str(
            metrics.get("sourceVideoSha256")
            or ((metrics.get("sourceFootSupportEvidence") or {}).get("sourceVideoSha256"))
            or ""
        ).casefold()
        if (video_path is None or not video_path.is_file() or len(expected_hash) != 64):
            return None
        try:
            if hashlib.sha256(video_path.read_bytes()).hexdigest() != expected_hash:
                return None
            from .source_pose_evidence import verify_source_pose
            return {**verify_source_pose(embedded, video_path), "sourceVideoSha256": expected_hash}
        except (OSError, ValueError, TypeError, AttributeError):
            return None
    reference_path_value = metrics.get("sourcePoseReferencePath")
    if not reference_path_value:
        return None
    return load_verified_source_pose_reference(
        Path(str(reference_path_value)).expanduser().resolve(),
        video_path,
    )


def materialized_source_pose_fidelity_metrics(
    *,
    source_pose_payload: dict[str, Any] | None,
    output_motion_payload: dict[str, Any] | None,
    required: bool = False,
) -> dict[str, Any]:
    """Verify that the final retained skeleton still represents the source pose.

    This gate runs on the durable selected input and final skeleton, so retained
    artifacts remain revalidatable after inference-only RECONSTRUCTION intermediates are
    cleaned. Normalized time and similarity fitting make it independent of
    frame rate, camera scale, translation, horizontal world axis, and mirroring.
    """
    if not isinstance(source_pose_payload, dict):
        return {
            "available": False,
            "required": required,
            "passed": not required,
            "rejectionReasons": (
                ["materialized_source_pose_fidelity_unavailable"]
                if required
                else []
            ),
            "skippedReason": "materialized_source_pose_reference_unavailable",
        }
    if not isinstance(output_motion_payload, dict):
        return {
            "available": False,
            "required": required,
            "passed": not required,
            "rejectionReasons": (
                ["materialized_source_pose_fidelity_unavailable"]
                if required
                else []
            ),
            "skippedReason": "materialized_output_motion_payload_unavailable",
        }
    _, materialization_angle_metrics = (
        source_pose_comparison_payload_for_materialized_output(output_motion_payload)
    )
    from .pose_fidelity import materialized_camera_pose_fidelity_metrics
    metrics = materialized_camera_pose_fidelity_metrics(source_pose_payload, output_motion_payload)
    if materialization_angle_metrics.get("available"):
        # Evaluate the delivered pose. Adding unsigned 3D correction angles to
        # projected source errors penalized successful repairs, mixed different
        # joint sets, and could preserve errors from the pre-repair snapshot.
        metrics["comparisonBasis"] = "materialized_output_joints"
        metrics["materializationAnglePreservation"] = materialization_angle_metrics
        metrics["materializationAnglePreservation"]["role"] = "diagnostic_not_quality_verdict"
    comparable_ratio = optional_float_or_default(
        metrics.get("comparableFrameRatio"),
        0.0,
    )
    gate_applied = bool(
        metrics.get("available")
        and comparable_ratio >= MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO
    )
    rejection_reasons: list[str] = []
    signed_margins = {
        "comparableFrameRatio": comparable_ratio
        - MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO,
    }
    endpoint_checks = {}
    if required and not gate_applied:
        rejection_reasons.append("materialized_source_pose_fidelity_unavailable")
    if gate_applied:
        if required and any(metric.get("comparisonUnresolved") for metric in metrics.get("perAngleEndpointMetrics", {}).values()):
            rejection_reasons.append("materialized_source_pose_fidelity_unavailable")
        endpoint_checks = {
            name: not materialized_source_endpoint_mismatch_is_decisive(metrics, name, metric)
            for name, metric in metrics.get("perAngleEndpointMetrics", {}).items()
        }
        if not all(endpoint_checks.values()):
            rejection_reasons.append("materialized_source_endpoint_pose_mismatch")
        p90_joint_error = parse_optional_float(metrics.get("p90JointErrorBodyRatio"))
        median_lower_error = parse_optional_float(
            metrics.get("medianLowerJointErrorBodyRatio")
        )
        if p90_joint_error is not None:
            signed_margins["p90JointErrorBodyRatio"] = (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO - p90_joint_error)
        if median_lower_error is not None:
            signed_margins["medianLowerJointErrorBodyRatio"] = (
                MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
                - median_lower_error)
        if (
            p90_joint_error is not None
            and p90_joint_error
            > MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO
        ):
            rejection_reasons.append("materialized_source_pose_joint_mismatch")
        if (
            median_lower_error is not None
            and median_lower_error
            > MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
        ):
            rejection_reasons.append("materialized_source_support_posture_mismatch")
        if source_pose_angle_mismatch_is_corroborated(
            metrics,
            threshold_degrees=MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES,
        ):
            rejection_reasons.append("materialized_source_joint_angle_mismatch")
    return {
        **metrics,
        "required": required,
        "passed": not rejection_reasons,
        "rejectionReasons": rejection_reasons,
        "gateApplied": gate_applied,
        "signedSourceMargins": signed_margins,
        "sourceEndpointChecks": endpoint_checks,
        "thresholds": {
            "minComparableFrameRatio": MATERIALIZED_SOURCE_FIDELITY_MIN_COMPARABLE_FRAME_RATIO,
            "maxP90JointErrorBodyRatio": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ERROR_BODY_RATIO
            ),
            "maxMedianLowerJointErrorBodyRatio": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_MEDIAN_LOWER_JOINT_ERROR_BODY_RATIO
            ),
            "maxP90JointAngleErrorDegrees": (
                MATERIALIZED_SOURCE_FIDELITY_MAX_P90_JOINT_ANGLE_ERROR_DEGREES
            ),
        },
    }


def source_pose_comparison_payload_for_materialized_output(
    output_motion_payload: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    frames = output_motion_payload.get("frames")
    if not isinstance(frames, list) or not frames:
        return output_motion_payload, {"available": False, "reason": "frames_unavailable"}
    comparison_frames: list[dict[str, Any]] = []
    angle_deltas: list[float] = []
    for frame in frames:
        if not isinstance(frame, dict):
            return output_motion_payload, {"available": False, "reason": "invalid_frame"}
        source_joints = frame.get("sourceJoints")
        output_joints = frame.get("joints")
        if not isinstance(source_joints, dict) or not isinstance(output_joints, dict):
            return output_motion_payload, {
                "available": False,
                "reason": "pre_bake_source_joints_unavailable",
            }
        comparison_frames.append(
            {
                "timeSec": frame.get("sourceTimeSec", frame.get("timeSec")),
                "joints": source_joints,
            }
        )
        for _name, start_joint, mid_joint, end_joint in kinematic_angle_specs():
            source_angle = joint_angle_from_payload(
                source_joints, start_joint, mid_joint, end_joint
            )
            output_angle = joint_angle_from_payload(
                output_joints, start_joint, mid_joint, end_joint
            )
            if source_angle is not None and output_angle is not None:
                angle_deltas.append(abs(source_angle - output_angle))
    comparison_payload = {
        **output_motion_payload,
        "frames": comparison_frames,
    }
    return comparison_payload, {
        "available": bool(angle_deltas),
        "sampleCount": len(angle_deltas),
        "medianAngleDeltaDegrees": statistics.median(angle_deltas) if angle_deltas else None,
        "p90AngleDeltaDegrees": numeric_percentile(angle_deltas, 0.90) if angle_deltas else None,
        "maxAngleDeltaDegrees": max(angle_deltas) if angle_deltas else None,
    }


def source_pose_chain_has_spatial_mismatch(
    metrics: dict[str, Any],
    name: str,
    *,
    min_body_ratio: float = 0.03,
) -> bool:
    from .pose_fidelity import ANGLE_CHAINS
    errors = metrics.get("perJointMedianErrorBodyRatio") or {}
    # A projected angle alone cannot establish material source-pose loss.
    return any(
        (parse_optional_float(errors.get(joint)) or 0.0) > min_body_ratio
        for joint in ANGLE_CHAINS.get(name, ())
    )


def materialized_source_endpoint_mismatch_is_decisive(
    metrics: dict[str, Any],
    name: str,
    metric: dict[str, Any] | None = None,
) -> bool:
    """Hard-kill only when endpoint error is well-conditioned and spatially clear.

    Endpoint angles are compared in camera-frame 3D (2D landmarks lifted with
    motion depth). Soft-demote hard-kill until that signal is proven reliable:
    skip when the chain has many unobservable/degenerate samples (>=25%), or
    when spatial corroboration is weak. Clear, well-conditioned mismatches with
    strong spatial error still hard-kill.
    """
    detail = metric if isinstance(metric, dict) else (metrics.get("perAngleEndpointMetrics") or {}).get(name)
    if not isinstance(detail, dict) or not detail.get("mismatch"):
        return False
    conditioned = int(detail.get("conditionedSampleCount") or 0)
    foreshortened = int(detail.get("outputForeshortenedSampleCount") or 0)
    observed = conditioned + foreshortened
    if observed > 0 and foreshortened / observed >= 0.25:
        return False
    # Stronger than the soft 0.03 used for multi-region angle corroboration.
    return source_pose_chain_has_spatial_mismatch(metrics, name, min_body_ratio=0.06)


def source_pose_angle_mismatch_is_corroborated(
    metrics: dict[str, Any],
    *,
    threshold_degrees: float,
) -> bool:
    """Require multiple independent joint chains for an angle-only rejection."""
    p90_angle_error = parse_optional_float(metrics.get("p90JointAngleErrorDegrees"))
    if p90_angle_error is None or p90_angle_error <= threshold_degrees:
        return False
    per_angle = metrics.get("perAngleMedianErrorDegrees")
    if not isinstance(per_angle, dict):
        return False
    # Shoulder and elbow errors share observations and are not independent.
    regions = {name.split("_")[0] + ("_arm" if name.endswith(("shoulder", "elbow")) else "_leg")
               for name, raw_value in per_angle.items()
               if (value := parse_optional_float(raw_value)) is not None
               and value > threshold_degrees and source_pose_chain_has_spatial_mismatch(metrics, name)}
    return len(regions) >= 2


def joint_points_from_frames(
    frames: list[dict[str, Any]],
    *,
    joint_name: str,
) -> list[list[float]]:
    points: list[list[float]] = []
    for frame in frames:
        joints = frame.get("joints") if isinstance(frame, dict) else None
        point = joints.get(joint_name) if isinstance(joints, dict) else None
        if isinstance(joints, dict) and joint_name.endswith("_heel"):
            side = joint_name.removesuffix("_heel")
            ankle, toe = joints.get(f"{side}_ankle"), joints.get(f"{side}_foot")
            # Pair landmarks within a frame; independently filtered lists can
            # have equal lengths but refer to different missing-frame times.
            point = (
                [ankle[axis] - HEEL_BEHIND_ANKLE_RATIO * (toe[axis] - ankle[axis]) for axis in range(3)]
                if is_point3(ankle) and is_point3(toe) else None
            )
        if is_point3(point):
            points.append([float(value) for value in point])
    return points


def observed_ground_support_plane_y(
    frames: list[dict[str, Any]],
    foot_contact_intervals: list[dict[str, Any]],
    source_foot_support_evidence: dict[str, Any] | None,
    render_floor_y: float | None,
) -> tuple[float | None, str]:
    """Independent ground plane for planted feet.

    One labeled plant cannot be its own floor. Two observed ground sides define
    the contact plane, so a bench-derived renderFloorY does not fail gym-floor
    feet. A single *resolved* ground plant still uses renderFloorY.

    The ankle-height-only fallback reports ``worldHeightResolved: False``: it
    may prove presence/stationarity but never owns a scene plane. Only resolved
    contacts participate in the plane; when fewer than two sides resolve, the
    scene floor is used instead of inventing a height from unresolved feet.
    """
    from .support_contacts import is_observed_ground_contact, source_contact_is_ankle_height_only

    by_side: dict[str, list[float]] = {}
    resolved_by_side: dict[str, list[float]] = {}
    for interval in foot_contact_intervals:
        if not is_observed_ground_contact(interval, source_foot_support_evidence):
            continue
        joint_name = str(interval.get("jointName") or "")
        side = joint_name.split("_", 1)[0]
        if side not in {"left", "right"}:
            continue
        if interval.get("contactState") == "heel_only":
            joint_name = f"{side}_heel"
        start_frame = int(interval["startFrame"])
        end_frame = int(interval["endFrame"])
        points = joint_points_from_frames(
            frames[start_frame : end_frame + 1],
            joint_name=joint_name,
        )
        if len(points) < 3:
            continue
        by_side.setdefault(side, []).extend(float(point[1]) for point in points)
        if not source_contact_is_ankle_height_only(interval):
            resolved_by_side.setdefault(side, []).extend(
                float(point[1]) for point in points
            )
    if isinstance(source_foot_support_evidence, dict):
        body_support = source_foot_support_evidence.get("bodySupport") or {}
        observation = source_foot_support_evidence.get("bodySupportObservation") or {}
        if not isinstance(body_support, dict):
            body_support = {}
        from .support_answers import validated_body_support_answer
        observation_answer = validated_body_support_answer(observation) or {}
        confirmed_ground_feet = {
            f"{side}_foot"
            for side in ("left", "right")
            if observation_answer
            and observation_answer.get(f"{side}Foot")
            in {"stationary_full_sole", "stationary_forefoot"}
            and observation_answer.get(f"{side}FootSurface") == "ground"
        }
        stationary_joints = set(body_support.get("stationaryJoints") or [])
        support_evidence_hash = observation.get("sourceVideoSha256")
        if (
            isinstance(body_support, dict)
            and body_support.get("required")
            and body_support.get("status") == "confirmed"
            and support_evidence_hash
            and body_support.get("sourceVideoSha256") == support_evidence_hash
        ):
            for group in body_support.get("coplanarGroups", []):
                if not isinstance(group, dict):
                    continue
                joints = set(group.get("joints") or [])
                # Exact-source support review plus stationary source pose
                # tracks can confirm bilateral ground contact even when the
                # foot-patch detector has no interval for one obscured foot.
                # Use the explicit plane in that case instead of silently
                # falling back to a possibly unrelated renderFloorY.
                if not {"left_foot", "right_foot"}.issubset(
                    joints & stationary_joints & confirmed_ground_feet
                ):
                    continue
                normal = group.get("normal") or []
                try:
                    normal_y = float(normal[1])
                    normal_length = math.sqrt(sum(float(value) ** 2 for value in normal))
                    plane_offset = float(group["planeOffsetMeters"])
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if (
                    normal_length <= 1e-8
                    or abs(normal_y / normal_length) < 1.0 - 1e-6
                    or not math.isfinite(plane_offset)
                ):
                    continue
                # The explicit body-support plane is the acceptance target.
                # Re-estimating it from the already-drifting reconstructed
                # feet simply preserves their vertical error.
                return (
                    plane_offset / (normal_y / normal_length),
                    "confirmed_body_support_geometry",
                )
    if len(resolved_by_side) >= 2:
        samples = [
            value for values in resolved_by_side.values() for value in values
        ]
        return statistics.median(samples), "observed_ground_contacts"
    if len(resolved_by_side) == 1 and render_floor_y is not None:
        # A single resolved plant cannot define a plane on its own; the scene
        # floor is the remaining independent (pre-correction) authority.
        return float(render_floor_y), "single_resolved_ground_contact_render_floor"
    if len(by_side) >= 2:
        samples = [value for values in by_side.values() for value in values]
        return statistics.median(samples), "observed_ground_contacts"
    if render_floor_y is not None:
        return float(render_floor_y), "render_floor"
    return None, "unavailable"


def source_contact_is_ankle_height_only(interval: dict[str, Any]) -> bool:
    """Whether a foot contact proves ankle presence only, not a material patch.

    ``foot_contact_observation`` emits this fallback when the dense forefoot
    anchor is not stationary but an independently observed source-pose ankle
    is. It sets ``verticalOnly`` without a resolved world height, so only
    contact presence and the loose source articulation allowance are proven.
    Intermediate producers may drop the textual ``source`` provenance, so an
    explicit ``worldHeightResolved: False`` carries the same authority.
    """
    from .support_contacts import source_contact_is_ankle_height_only as _shared_predicate

    return _shared_predicate(interval)


def source_confirmed_support_stationarity_metrics(
    motion_payload: dict[str, Any],
    source_foot_support_evidence: dict[str, Any] | None,
    *,
    pre_correction_plane: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Check that RECONSTRUCTION preserves support which is stationary in source pixels.

    Unsupported, moving, or unavailable feet do not fail it. Full-clip ankle
    proxies retain their articulation allowance; explicitly observed contact
    patches use the local planted-contact limit, including full-clip plants.

    ``pre_correction_plane`` carries the support plane measured before any
    whole-body placement shift. When supplied, corrected heights are judged
    against that stored plane instead of one re-derived from the corrected pose
    (which would make a global relocation undetectable).
    """
    import numpy as np

    frames = motion_frames_from_export_payload(motion_payload)
    # Cycle selection rebases contact intervals onto the exported frames.
    # The caller may still hold evidence for the full source clip; applying
    # those ratios to a cropped repetition tests swing frames as planted feet.
    already_motion_space = (
        isinstance(source_foot_support_evidence, dict)
        and isinstance(source_foot_support_evidence.get("motionSpaceMapping"), dict)
    )
    local_support_evidence = baked_source_support_evidence(motion_payload)
    if local_support_evidence is None:
        local_support_evidence = (
            source_foot_support_evidence
            if already_motion_space
            else baked_source_support_evidence(
                motion_payload,
                evidence_override=source_foot_support_evidence,
            )
        )
    if local_support_evidence is not None:
        from .support_contacts import motion_space_support_evidence

        source_foot_support_evidence = motion_space_support_evidence(
            motion_payload,
            evidence_override=local_support_evidence,
        )
    elif isinstance(source_foot_support_evidence, dict):
        from .support_contacts import motion_space_support_evidence

        source_foot_support_evidence = motion_space_support_evidence(
            motion_payload,
            evidence_override=source_foot_support_evidence,
        )
    contact_intervals = source_contact_intervals_from_evidence(
        source_foot_support_evidence,
        frame_count=len(frames),
    )
    foot_contact_intervals = [
        interval
        for interval in contact_intervals
        if str(interval.get("supportKind") or "foot") in {"foot", "observed_foot_patch"}
        and is_stationary_contact(interval)
        and str(interval.get("jointName") or "").startswith(("left_", "right_"))
    ]
    if not foot_contact_intervals:
        return {
            "required": False,
            "evaluated": False,
            "passed": True,
            "reason": "no_source_confirmed_foot_support_intervals",
            "rejectionReasons": [],
            "sides": {},
        }

    body_spans = [body_span_for_frame(frame) for frame in frames]
    body_spans = [span for span in body_spans if span > 1e-6]
    body_span = statistics.median(body_spans) if body_spans else 0.0
    if len(frames) < DETERMINISTIC_SUPPORT_MIN_SAMPLE_COUNT or body_span <= 1e-6:
        return {
            "required": True,
            "evaluated": False,
            "passed": True,
            "reason": "baseline_support_measurement_unavailable",
            "rejectionReasons": [],
            "frameCount": len(frames),
            "bodySpan": body_span,
            "sides": {},
        }

    render_floor_y = parse_optional_float(motion_payload.get("renderFloorY"))
    stored_plane = (
        parse_optional_float((pre_correction_plane or {}).get("supportPlaneY"))
        if isinstance(pre_correction_plane, dict)
        else None
    )
    if stored_plane is not None:
        support_plane_y = stored_plane
        support_plane_source = str(
            (pre_correction_plane or {}).get("supportPlaneSource")
            or "pre_correction_support_plane"
        )
    else:
        support_plane_y, support_plane_source = observed_ground_support_plane_y(
            frames,
            foot_contact_intervals,
            source_foot_support_evidence,
            render_floor_y,
        )

    chunk_range_threshold = float(
        source_foot_support_evidence.get(
            "chunkCenterRangeRatioThreshold",
            SOURCE_POSE_SUPPORT_STATIONARY_CHUNK_RANGE_RATIO_THRESHOLD,
        )
    )
    endpoint_threshold = float(
        source_foot_support_evidence.get(
            "endpointDisplacementRatioThreshold",
            SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD,
        )
    )
    rejection_reasons: list[str] = []
    side_metrics: dict[str, Any] = {}
    evaluated_side_count = 0
    material_points = None
    material_points_attempted = False
    for side in ("left", "right"):
        side_intervals = [
            interval
            for interval in foot_contact_intervals
            if str(interval.get("jointName") or "").startswith(f"{side}_")
        ]
        if not side_intervals:
            continue
        source_feet = source_foot_support_evidence.get("feet")
        source_foot = (
            source_feet.get(side)
            if isinstance(source_feet, dict)
            and isinstance(source_feet.get(side), dict)
            else {}
        )
        source_full_range_ratio = parse_optional_float(
            source_foot.get("chunkCenterRangeRatio")
        )
        source_full_endpoint_ratio = parse_optional_float(
            source_foot.get("endpointDisplacementRatio")
        )
        evaluated_intervals: list[dict[str, Any]] = []
        observed_anchor_points: dict[tuple[str, str, int | None], list[list[float]]] = {}
        for interval in side_intervals:
            start_frame = int(interval["startFrame"])
            end_frame = int(interval["endFrame"])
            interval_frames = frames[start_frame : end_frame + 1]
            source_joint_name = str(interval["jointName"])
            joint_name = source_joint_name
            ankle_height_only = source_contact_is_ankle_height_only(interval)
            if ankle_height_only:
                joint_name = f"{side}_ankle"
            elif source_joint_name.endswith("_ankle"):
                foot_joint_name = source_joint_name.removesuffix("_ankle") + "_foot"
                foot_points = joint_points_from_frames(
                    interval_frames,
                    joint_name=foot_joint_name,
                )
                if len(foot_points) >= max(3, int(len(interval_frames) * 0.60)):
                    joint_name = foot_joint_name
            points = joint_points_from_frames(interval_frames, joint_name=joint_name)
            if (not ankle_height_only
                    and interval.get("supportKind") == "observed_foot_patch"
                    and interval.get("contactState") == "toe_only"):
                if not material_points_attempted:
                    material_points_attempted = True
                    # Keep the candidate keyframe stack separate from the
                    # joint samples in ``points``: a sampler that raises or
                    # returns nothing usable must leave the joint fallback
                    # intact instead of crashing on, or measuring, the stack.
                    keyframe_candidate_points = None
                    try:
                        from .foot_geometry import sample_material_foot_points
                        joint_names = motion_payload.get("jointNames")
                        if (
                            not isinstance(motion_payload.get("fixedRig"), dict)
                            and isinstance(joint_names, list)
                            and joint_names
                        ):
                            keyframe_candidate_points = np.asarray(
                                [[frame["joints"][name] for name in joint_names]
                                 for frame in frames], dtype=float,
                            )
                        material_points = sample_material_foot_points(
                            motion_payload, list(range(len(frames))),
                            points=keyframe_candidate_points)
                    except (KeyError, ValueError, TypeError, IndexError):
                        material_points = None
                if isinstance(material_points, dict) and side in material_points:
                    toe_points = material_points[side].get("toe")
                    if toe_points is not None and len(toe_points) == len(frames):
                        candidate_points = toe_points[start_frame:end_frame + 1].tolist()
                        if all(len(point) == 3 and all(math.isfinite(float(v)) for v in point)
                               for point in candidate_points):
                            points = candidate_points
                            joint_name = f"{side}_material_toe"
            if interval.get("contactState") == "heel_only":
                joint_name = f"{side}_heel"
                points = joint_points_from_frames(interval_frames, joint_name=joint_name)
                if not points:
                    from .heel_contacts import HeelContacts
                    ankle, toe = f"{side}_ankle", f"{side}_foot"
                    pairs = [[frame['joints'][ankle], frame['joints'][toe]] for frame in interval_frames
                             if ankle in frame.get('joints', {}) and toe in frame.get('joints', {})]
                    points = (HeelContacts([(0, 1)], None, None).positions(np.asarray(pairs))[:, 0].tolist()
                              if pairs else [])
            expected_count = max(1, end_frame - start_frame + 1)
            coverage_ratio = len(points) / expected_count
            interval_metric: dict[str, Any] = {
                **interval,
                "sourceJointName": source_joint_name,
                "evaluatedJointName": joint_name,
                "sampleCount": len(points),
                "coverageRatio": coverage_ratio,
                "evaluated": False,
            }
            if coverage_ratio < 0.60 or len(points) < 3:
                evaluated_intervals.append(interval_metric)
                continue
            if interval.get("anchorGroupId"):
                # Relocation compares episode anchors; sliding is measured below.
                anchor_samples = points[:max(3, math.ceil(len(points) * 0.10))]
                observed_anchor_points.setdefault(
                    (
                        joint_name,
                        str(interval["anchorGroupId"]),
                        interval.get("airborneEpoch"),
                    ), []
                ).append([statistics.median(point[axis] for point in anchor_samples)
                          for axis in range(3)])
            axis_ranges = [
                max(point[axis] for point in points) - min(point[axis] for point in points)
                for axis in range(3)
            ]
            range_ratio = math.sqrt(sum(value * value for value in axis_ranges)) / body_span
            vertical_range_ratio = axis_ranges[1] / body_span
            endpoint_displacement_ratio = math.dist(points[0], points[-1]) / body_span
            is_full_clip_interval = start_frame == 0 and end_frame == len(frames) - 1
            full_clip_proxy = is_full_clip_interval and interval.get("supportKind") != "observed_foot_patch"
            interval_range_threshold = (
                chunk_range_threshold
                if full_clip_proxy
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            interval_endpoint_threshold = (
                endpoint_threshold
                if full_clip_proxy
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            # Keep the same planted-foot limits used on source pixels.
            # Do not tighten them from 2D source stillness: RECONSTRUCTION 3D ankle
            # travel is a different quantity and routinely exceeds a still
            # 2D support foot during kneeling rollouts, split squats, and
            # similar work without visible skating in the Wear preview.
            if source_full_range_ratio is not None:
                interval_range_threshold = max(
                    interval_range_threshold,
                    source_full_range_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            if source_full_endpoint_ratio is not None:
                interval_endpoint_threshold = max(
                    interval_endpoint_threshold,
                    source_full_endpoint_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            source_local_contact_range_ratio = parse_optional_float(
                interval.get("medianLocalRangeRatio")
            )
            support_plane_range_threshold = (
                source_local_contact_range_ratio
                * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO
                if source_local_contact_range_ratio is not None
                else SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            )
            # The unresolved ankle-height fallback has no local patch range to
            # bound it. A fixed 5.5% body allowance would let an actually
            # static source foot float freely; the producer's own measured
            # full-range articulation is tighter when the source foot is still.
            # Take the smaller bound so this can only tighten the existing
            # allowance, never relax it.
            if (
                ankle_height_only
                and source_local_contact_range_ratio is None
                and source_full_range_ratio is not None
            ):
                support_plane_range_threshold = min(
                    support_plane_range_threshold,
                    source_full_range_ratio
                    * SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER
                    + SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO,
                )
            # Returning to the anchor does not undo sliding during contact.
            #
            # The 5 mm patch tolerance is a *resolved material patch* limit. An
            # ankle-height fallback is not resolved: the producer only proved
            # ankle presence at the source pose's own (much looser) local
            # stationarity, and explicitly reported ``worldHeightResolved:
            # False``. Judging that fallback against a 5 mm shoe-point limit
            # rejects the source's own motion (measured: 74 mm ankle travel on
            # a source-exact 55-frame woodchopper loop). Keep the source-derived
            # articulation allowance for it; every resolved patch keeps 5 mm.
            evaluates_material_point = not ankle_height_only
            if (interval.get("supportKind") == "observed_foot_patch"
                    and evaluates_material_point):
                from .surface_binding import observed_foot_patch_stationarity_threshold
                patch_threshold = observed_foot_patch_stationarity_threshold(body_span)
                interval_range_threshold = min(interval_range_threshold, patch_threshold)
                interval_endpoint_threshold = min(interval_endpoint_threshold, patch_threshold)
                support_plane_range_threshold = min(support_plane_range_threshold, patch_threshold)
            stationarity_margins = {
                "verticalRange": support_plane_range_threshold - vertical_range_ratio,
            }
            if not (interval.get("verticalOnly") is True
                    and interval.get("contactState") != "heel_only"):
                range_margin = interval_range_threshold - range_ratio
                if joint_name.endswith("_ankle"):
                    range_margin = max(
                        range_margin, interval_endpoint_threshold - endpoint_displacement_ratio)
                stationarity_margins["rangeOrQualifiedEndpoint"] = range_margin
            stationary = all(margin >= 0. for margin in stationarity_margins.values())
            from .support_contacts import is_observed_ground_contact
            source_ground_patch = is_observed_ground_contact(interval, source_foot_support_evidence)
            floor_error_ratio = (
                abs(statistics.median(point[1] for point in points) - support_plane_y) / body_span
                if support_plane_y is not None and source_ground_patch
                else None
            )
            if floor_error_ratio is not None and floor_error_ratio > .06:
                rejection_reasons.append(f"{side}_source_confirmed_support_off_floor")
            interval_metric.update(
                {
                    "evaluated": True,
                    "stationary": stationary,
                    "stationarityMarginsBodyRatio": stationarity_margins,
                    "floorErrorBodyRatio": floor_error_ratio,
                    "onSupportPlane": floor_error_ratio <= .06 if floor_error_ratio is not None else None,
                    "rangeRatio": range_ratio,
                    "verticalRangeRatio": vertical_range_ratio,
                    "supportPlaneRangeRatioThreshold": support_plane_range_threshold,
                    "endpointDisplacementRatio": endpoint_displacement_ratio,
                    "rangeRatioThreshold": interval_range_threshold,
                    "endpointDisplacementRatioThreshold": interval_endpoint_threshold,
                    "sourceObservedRangeRatio": source_full_range_ratio,
                    "sourceObservedEndpointDisplacementRatio": source_full_endpoint_ratio,
                }
            )
            evaluated_intervals.append(interval_metric)
            evaluated_side_count += 1
            if not stationary:
                rejection_reasons.append(f"{side}_source_confirmed_support_slides")
        evaluated_for_side = [metric for metric in evaluated_intervals if metric["evaluated"]]
        anchor_group_metrics = []
        for (joint_name, group_id, airborne_epoch), points in observed_anchor_points.items():
            spread = math.sqrt(sum(
                (max(point[axis] for point in points) - min(point[axis] for point in points)) ** 2
                for axis in range(3)
            )) / body_span
            passed = spread <= SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD
            anchor_group_metrics.append({"anchorGroupId": group_id, "jointName": joint_name,
                                         "airborneEpoch": airborne_epoch,
                                         "rangeBodyRatio": spread, "passed": passed,
                                         "marginBodyRatio":
                                             SOURCE_POSE_CONTACT_LOCAL_RANGE_RATIO_THRESHOLD - spread})
            if not passed:
                rejection_reasons.append(f"{side}_source_confirmed_anchor_relocated")
        side_metrics[side] = {
            "evaluated": bool(evaluated_for_side),
            "stationary": all(bool(metric.get("stationary")) for metric in evaluated_for_side),
            "intervalCount": len(evaluated_intervals),
            "evaluatedIntervalCount": len(evaluated_for_side),
            "intervals": evaluated_intervals,
            "anchorGroups": anchor_group_metrics,
        }
    return {
        "required": True,
        "evaluated": evaluated_side_count > 0,
        "passed": not rejection_reasons,
        "reason": (
            "motion_preserves_source_confirmed_support"
            if not rejection_reasons
            else "motion_contradicts_source_confirmed_support"
        ),
        "rejectionReasons": dedupe_text(rejection_reasons),
        "frameCount": len(frames),
        "bodySpan": body_span,
        "chunkCenterRangeRatioThreshold": chunk_range_threshold,
        "endpointDisplacementRatioThreshold": endpoint_threshold,
        "supportPlaneY": support_plane_y,
        "supportPlaneSource": support_plane_source,
        "sides": side_metrics,
    }


def point3_to_float_list(point: Any) -> list[float]:
    return [float(point[0]), float(point[1]), float(point[2])]


def joint_angle_from_payload(
    joints: dict[str, Any],
    start_joint: str,
    mid_joint: str,
    end_joint: str,
) -> float | None:
    start = joints.get(start_joint)
    mid = joints.get(mid_joint)
    end = joints.get(end_joint)
    if not is_point3(start) or not is_point3(mid) or not is_point3(end):
        return None
    return joint_angle_degrees(
        [float(start[0]), float(start[1]), float(start[2])],
        [float(mid[0]), float(mid[1]), float(mid[2])],
        [float(end[0]), float(end[1]), float(end[2])],
    )


def skeleton_joint_tracks_and_body_height(
    frames: list[dict[str, Any]],
    joint_names: list[str],
) -> tuple[dict[str, list[list[float]]], float]:
    joint_tracks: dict[str, list[list[float]]] = {joint_name: [] for joint_name in joint_names}
    frame_body_spans: list[float] = []
    for frame in frames:
        joints = frame.get("joints")
        frame_points: list[list[float]] = []
        if isinstance(joints, dict):
            for joint_name in joint_names:
                point = joints.get(joint_name)
                if is_point3(point):
                    point3 = [float(point[0]), float(point[1]), float(point[2])]
                    joint_tracks[joint_name].append(point3)
                    frame_points.append(point3)
        if frame_points:
            axis_ranges = [
                max(point[axis] for point in frame_points)
                - min(point[axis] for point in frame_points)
                for axis in range(3)
            ]
            frame_body_spans.append(math.sqrt(sum(value * value for value in axis_ranges)))
    return joint_tracks, statistics.median(frame_body_spans) if frame_body_spans else 0.0


def compute_distal_step_spike_metrics(
    joint_tracks: dict[str, list[list[float]]],
    *,
    root_joint: str,
    body_height: float,
    fps: float = 30.,
) -> dict[str, Any]:
    root_points = joint_tracks.get(root_joint, [])
    if not root_points:
        return {
            "severe": False,
            "score": 1.0,
            "maxSeverity": 0.0,
            "maxUncoordinatedSeverity": 0.0,
            "maxStepRatio": 0.0,
            "maxStepBodyRatio": 0.0,
            "joint": None,
            "frameIndex": None,
            "coordinatedCounterpartMotion": False,
        }
    candidates = [
        joint_name
        for joint_name in joint_tracks
        if is_distal_plausibility_joint(joint_name)
    ]
    max_step_ratio = 0.0
    max_step_body_ratio = 0.0
    max_severity = 0.0
    max_uncoordinated_severity = 0.0
    max_coordinated_snap_severity = 0.0
    max_joint = None
    max_frame_index = None
    max_step_coordinated_counterpart_motion = False
    threshold_exceedance_count = 0
    max_consecutive_threshold_exceedance_count = 0
    for joint_name in candidates:
        points = joint_tracks[joint_name]
        if len(points) != len(root_points) or len(points) < 3:
            continue
        relative_points = [
            [point[axis] - root_point[axis] for axis in range(3)]
            for point, root_point in zip(points, root_points)
        ]
        steps = [
            point_distance(relative_points[index], relative_points[index - 1])
            for index in range(1, len(relative_points))
        ]
        positive_steps = [step for step in steps if step > 1e-7]
        if len(positive_steps) < 2:
            continue
        median_step = statistics.median(positive_steps)
        if median_step <= 1e-7:
            continue
        consecutive_threshold_exceedance_count = 0
        for index, step in enumerate(steps, start=1):
            step_ratio = step / median_step
            step_body_ratio = step / body_height
            severity = min(
                step_ratio / KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
                step_body_ratio / KINEMATIC_DISTAL_STEP_BODY_RATIO,
            )
            coordinated_counterpart_motion = distal_step_has_coordinated_counterpart(
                joint_name,
                index,
                relative_points=relative_points,
                joint_tracks=joint_tracks,
                root_points=root_points,
            )
            if severity >= 1.0 and not coordinated_counterpart_motion:
                threshold_exceedance_count += 1
                consecutive_threshold_exceedance_count += 1
                max_consecutive_threshold_exceedance_count = max(
                    max_consecutive_threshold_exceedance_count,
                    consecutive_threshold_exceedance_count,
                )
            else:
                consecutive_threshold_exceedance_count = 0
            if not coordinated_counterpart_motion:
                max_uncoordinated_severity = max(max_uncoordinated_severity, severity)
            else:
                # Coordination discounts ordinary fast motion, not a large
                # simultaneous tracking displacement of both limbs.
                max_coordinated_snap_severity = max(
                    max_coordinated_snap_severity,
                    min(step_ratio / KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
                        step_body_ratio / KINEMATIC_COORDINATED_SNAP_BODY_RATIO),
                )
            if severity > max_severity:
                max_severity = severity
                max_step_ratio = step_ratio
                max_step_body_ratio = step_body_ratio
                max_joint = joint_name
                max_frame_index = index
                max_step_coordinated_counterpart_motion = coordinated_counterpart_motion
    severe = (
        max_uncoordinated_severity >= KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_coordinated_snap_severity >= KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_consecutive_threshold_exceedance_count >= KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT
    )
    from .motion_metrics import track_discontinuity_metrics
    discontinuity = track_discontinuity_metrics(joint_tracks, root_joint=root_joint, fps=fps, body_height=body_height)
    severe = discontinuity['severe']
    score = 0.0 if severe else 1.0
    return {
        "discontinuity": discontinuity,
        "severe": severe,
        "score": score,
        "maxSeverity": max_severity,
        "maxUncoordinatedSeverity": max_uncoordinated_severity,
        "maxCoordinatedSnapSeverity": max_coordinated_snap_severity,
        "maxStepRatio": max_step_ratio,
        "maxStepBodyRatio": max_step_body_ratio,
        "joint": max_joint,
        "frameIndex": max_frame_index,
        "coordinatedCounterpartMotion": max_step_coordinated_counterpart_motion,
        "thresholdExceedanceCount": threshold_exceedance_count,
        "maxConsecutiveThresholdExceedanceCount": max_consecutive_threshold_exceedance_count,
        "isolatedSpikeSevereMultiplier": KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER,
        "ratioThreshold": KINEMATIC_DISTAL_STEP_SPIKE_RATIO,
        "bodyRatioThreshold": KINEMATIC_DISTAL_STEP_BODY_RATIO,
    }


def distal_step_has_coordinated_counterpart(
    joint_name: str,
    frame_index: int,
    *,
    relative_points: list[list[float]],
    joint_tracks: dict[str, list[list[float]]],
    root_points: list[list[float]],
) -> bool:
    """Distinguish coordinated limb motion from an isolated tracking jump."""
    chain_neighbor_joint_name = distal_terminal_chain_neighbor_joint(joint_name)
    if chain_neighbor_joint_name and joint_step_moves_coherently(
        chain_neighbor_joint_name,
        frame_index,
        reference_relative_points=relative_points,
        joint_tracks=joint_tracks,
        root_points=root_points,
    ):
        return True
    if joint_name.startswith("left_"):
        counterpart_name = f"right_{joint_name.removeprefix('left_')}"
    elif joint_name.startswith("right_"):
        counterpart_name = f"left_{joint_name.removeprefix('right_')}"
    else:
        return False
    return joint_step_moves_coherently(
        counterpart_name,
        frame_index,
        reference_relative_points=relative_points,
        joint_tracks=joint_tracks,
        root_points=root_points,
    )


def distal_terminal_chain_neighbor_joint(joint_name: str) -> str | None:
    if joint_name.endswith("_foot"):
        return joint_name.removesuffix("_foot") + "_ankle"
    if joint_name.endswith("_ankle"):
        return joint_name.removesuffix("_ankle") + "_foot"
    if joint_name.endswith("_hand"):
        return joint_name.removesuffix("_hand") + "_wrist"
    if joint_name.endswith("_wrist"):
        return joint_name.removesuffix("_wrist") + "_hand"
    return None


def joint_step_moves_coherently(
    joint_name: str,
    frame_index: int,
    *,
    reference_relative_points: list[list[float]],
    joint_tracks: dict[str, list[list[float]]],
    root_points: list[list[float]],
) -> bool:
    points = joint_tracks.get(joint_name, [])
    if (
        len(points) != len(root_points)
        or not 0 < frame_index < len(reference_relative_points)
    ):
        return False
    relative_previous = [
        points[frame_index - 1][axis] - root_points[frame_index - 1][axis]
        for axis in range(3)
    ]
    relative_current = [
        points[frame_index][axis] - root_points[frame_index][axis]
        for axis in range(3)
    ]
    movement = [
        reference_relative_points[frame_index][axis]
        - reference_relative_points[frame_index - 1][axis]
        for axis in range(3)
    ]
    related_movement = [
        relative_current[axis] - relative_previous[axis]
        for axis in range(3)
    ]
    previous_link_length = point_distance(
        reference_relative_points[frame_index - 1],
        relative_previous,
    )
    current_link_length = point_distance(
        reference_relative_points[frame_index],
        relative_current,
    )
    shorter_link_length = min(previous_link_length, current_link_length)
    if (
        shorter_link_length <= 1e-7
        or abs(current_link_length - previous_link_length) / shorter_link_length
        > KINEMATIC_BONE_LENGTH_VARIATION_RATIO
    ):
        return False
    movement_length = math.sqrt(sum(component * component for component in movement))
    related_length = math.sqrt(
        sum(component * component for component in related_movement)
    )
    if movement_length <= 1e-7 or related_length <= 1e-7:
        return False
    magnitude_ratio = related_length / movement_length
    if not 0.75 <= magnitude_ratio <= (1.0 / 0.75):
        return False
    direction_cosine = sum(
        component * related_component
        for component, related_component in zip(movement, related_movement)
    ) / (movement_length * related_length)
    return direction_cosine >= 0.8


def compute_joint_angle_step_metrics(joint_tracks: dict[str, list[list[float]]]) -> dict[str, Any]:
    max_angle_step = 0.0
    max_angle_name = None
    max_frame_index = None
    threshold_exceedance_count = 0
    max_consecutive_threshold_exceedance_count = 0
    for angle_name, start_joint, mid_joint, end_joint in kinematic_angle_specs():
        start_points = joint_tracks.get(start_joint, [])
        mid_points = joint_tracks.get(mid_joint, [])
        end_points = joint_tracks.get(end_joint, [])
        if not (len(start_points) == len(mid_points) == len(end_points)) or len(mid_points) < 3:
            continue
        angles = [
            joint_angle_degrees(start, mid, end)
            for start, mid, end in zip(start_points, mid_points, end_points)
        ]
        consecutive_threshold_exceedance_count = 0
        for index in range(1, len(angles)):
            if angles[index] is None or angles[index - 1] is None:
                consecutive_threshold_exceedance_count = 0
                continue
            angle_step = abs(float(angles[index]) - float(angles[index - 1]))
            if angle_step >= KINEMATIC_ANGLE_STEP_DEGREES:
                threshold_exceedance_count += 1
                consecutive_threshold_exceedance_count += 1
                max_consecutive_threshold_exceedance_count = max(
                    max_consecutive_threshold_exceedance_count,
                    consecutive_threshold_exceedance_count,
                )
            else:
                consecutive_threshold_exceedance_count = 0
            if angle_step > max_angle_step:
                max_angle_step = angle_step
                max_angle_name = angle_name
                max_frame_index = index
    severe = (
        max_angle_step >= KINEMATIC_ANGLE_STEP_DEGREES * KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER
        or max_consecutive_threshold_exceedance_count >= KINEMATIC_PERSISTENT_SPIKE_MIN_COUNT
    )
    score = clamp_unit(KINEMATIC_ANGLE_STEP_DEGREES / max(max_angle_step, KINEMATIC_ANGLE_STEP_DEGREES))
    return {
        "severe": severe,
        "score": score,
        "maxAngleStepDegrees": max_angle_step,
        "angle": max_angle_name,
        "frameIndex": max_frame_index,
        "thresholdExceedanceCount": threshold_exceedance_count,
        "maxConsecutiveThresholdExceedanceCount": max_consecutive_threshold_exceedance_count,
        "isolatedSpikeSevereMultiplier": KINEMATIC_ISOLATED_SPIKE_SEVERE_MULTIPLIER,
        "thresholdDegrees": KINEMATIC_ANGLE_STEP_DEGREES,
    }


def compute_bone_length_instability_metrics(
    joint_tracks: dict[str, list[list[float]]],
    *,
    body_height: float,
) -> dict[str, Any]:
    max_variation_ratio = 0.0
    max_variation_body_ratio = 0.0
    max_severity = 0.0
    max_bone = None
    for start_joint, end_joint in kinematic_bone_specs():
        start_points = joint_tracks.get(start_joint, [])
        end_points = joint_tracks.get(end_joint, [])
        if len(start_points) != len(end_points) or len(start_points) < 2:
            continue
        lengths = [
            point_distance(start, end)
            for start, end in zip(start_points, end_points)
        ]
        median_length = statistics.median(lengths)
        if median_length <= 1e-7:
            continue
        length_variation = max(lengths) - min(lengths)
        variation_ratio = length_variation / median_length
        variation_body_ratio = length_variation / body_height
        severity = min(
            variation_ratio / KINEMATIC_BONE_LENGTH_VARIATION_RATIO,
            variation_body_ratio / KINEMATIC_BONE_LENGTH_BODY_RATIO,
        )
        if severity > max_severity:
            max_severity = severity
            max_variation_ratio = variation_ratio
            max_variation_body_ratio = variation_body_ratio
            max_bone = f"{start_joint}:{end_joint}"
    severe = max_severity >= 1.0
    score = clamp_unit(1.0 / max(max_severity, 1.0))
    return {
        "severe": severe,
        "score": score,
        "maxSeverity": max_severity,
        "maxLengthVariationRatio": max_variation_ratio,
        "maxLengthVariationBodyRatio": max_variation_body_ratio,
        "bone": max_bone,
        "ratioThreshold": KINEMATIC_BONE_LENGTH_VARIATION_RATIO,
        "bodyRatioThreshold": KINEMATIC_BONE_LENGTH_BODY_RATIO,
    }


def is_distal_plausibility_joint(joint_name: str) -> bool:
    return any(
        joint_name.endswith(suffix)
        for suffix in ("_knee", "_ankle", "_foot", "_elbow", "_wrist", "_hand")
    )


def kinematic_angle_specs() -> tuple[tuple[str, str, str, str], ...]:
    return (
        ("left_knee", "left_hip", "left_knee", "left_ankle"),
        ("right_knee", "right_hip", "right_knee", "right_ankle"),
        ("left_ankle", "left_knee", "left_ankle", "left_foot"),
        ("right_ankle", "right_knee", "right_ankle", "right_foot"),
        ("left_elbow", "left_shoulder", "left_elbow", "left_wrist"),
        ("right_elbow", "right_shoulder", "right_elbow", "right_wrist"),
    )


def kinematic_bone_specs() -> tuple[tuple[str, str], ...]:
    return (
        ("left_hip", "left_knee"),
        ("left_knee", "left_ankle"),
        ("left_ankle", "left_foot"),
        ("right_hip", "right_knee"),
        ("right_knee", "right_ankle"),
        ("right_ankle", "right_foot"),
        ("left_shoulder", "left_elbow"),
        ("left_elbow", "left_wrist"),
        ("left_wrist", "left_hand"),
        ("right_shoulder", "right_elbow"),
        ("right_elbow", "right_wrist"),
        ("right_wrist", "right_hand"),
    )


def joint_angle_degrees(
    start: list[float],
    mid: list[float],
    end: list[float],
) -> float | None:
    start_vector = [start[axis] - mid[axis] for axis in range(3)]
    end_vector = [end[axis] - mid[axis] for axis in range(3)]
    start_length = point_length(start_vector)
    end_length = point_length(end_vector)
    if start_length <= 1e-9 or end_length <= 1e-9:
        return None
    alignment = sum(start_vector[axis] * end_vector[axis] for axis in range(3)) / (start_length * end_length)
    return math.degrees(math.acos(max(-1.0, min(1.0, alignment))))


def point_distance(left: list[float], right: list[float]) -> float:
    return math.sqrt(sum((left[axis] - right[axis]) ** 2 for axis in range(3)))


def point_length(point: list[float]) -> float:
    return math.sqrt(sum(component * component for component in point))


def source_frame_clock_path_for_video(video_path: Path) -> Path:
    from .source_frame_clock import source_frame_clock_path_for_video as clock_path_for_video

    return clock_path_for_video(video_path)


def cached_source_selection_matches_validation_mode(
    segment_selection_path: Path,
    *,
    pre_reconstruction_source_validation: bool,
    exercise_motion_contract_enabled: bool,
    exercise: ExerciseEntry | None = None,
    expected_contract: dict[str, Any] | None = None,
) -> bool:
    if not pre_reconstruction_source_validation:
        return True
    try:
        payload = loads_reconstruction_metadata(segment_selection_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not (
        bool(payload.get("preReconstructionSourceValidationEnabled"))
        or str(payload.get("sourcePrepReason")) == "pre_reconstruction_source_window_choice"
    ):
        return False
    if parse_optional_int(payload.get("sourceSelectionPolicyVersion")) != SOURCE_SELECTION_POLICY_VERSION:
        return False
    if exercise_motion_contract_enabled:
        if payload.get("exerciseMotionContractStatus") == "generation_failed":
            return False
        if not bool(payload.get("exerciseMotionContractEnabled")) and not payload.get("exerciseMotionContractStatus"):
            return False
        contract = payload.get("exerciseMotionContract")
        if (
            not isinstance(contract, dict)
            or not exercise_motion_contract_is_usable(contract, exercise=exercise)
            or exercise_motion_contract_uses_candidate_evidence(contract)
        ):
            return False
        if expected_contract is not None and not exercise_motion_contract_prompt_identity_matches(
            contract,
            expected_contract,
        ):
            return False
    exact_validation = payload.get("exactSourcePhaseValidation")
    if "connectedExactCutReview" in payload:
        try:
            exact_validation = _connected_refreshed_phase_metrics(payload) or exact_validation
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return False
    if not isinstance(exact_validation, dict):
        return False
    if (
        parse_optional_int(exact_validation.get("validationPolicyVersion"))
        != EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION
    ):
        return False
    if not exact_source_validation_effectively_passed(exact_validation):
        return False
    return True


def source_cut_ranking_has_vlm_approval(ranking: LoopRanking) -> bool:
    payload = ranking.payload if isinstance(ranking.payload, dict) else {}
    selected_scorecard = payload.get("selectedScorecard")
    selected_id = normalize_source_cut_candidate_id(payload.get("selectedCandidateId"))
    scorecards = {
        normalize_source_cut_candidate_id(row.get("id")): row
        for row in payload.get("sourceCutScorecardCandidates") or []
        if isinstance(row, dict)
    }
    if isinstance(selected_scorecard, dict):
        scorecards.setdefault(selected_id, selected_scorecard)
    return (
        bool(ranking.raw_response)
        and ranking.score >= SOURCE_CUT_MIN_SELECTED_SCORE
        and isinstance(selected_scorecard, dict)
        and selected_id in source_cut_semantically_pose_confirmable_candidate_ids(scorecards)
        and selected_scorecard.get("passed") is True
        and not selected_scorecard.get("rejectionReasons")
    )


def source_cut_confirmation_candidate_is_eligible(candidate: dict[str, Any]) -> bool:
    visual_integrity = candidate.get("visualIntegrity")
    if isinstance(visual_integrity, dict) and visual_integrity.get("passed") is False:
        chunking = candidate.get("chunking") if isinstance(candidate.get("chunking"), dict) else {}
        kinematic = str(chunking.get("strategy") or "") == KINEMATIC_CUT_STRATEGY
        reasons = visual_integrity.get("rejectionReasons")
        reason_set = {
            str(reason)
            for reason in (reasons if isinstance(reasons, list) else [])
        }
        pose_motion_recovered = source_cut_visual_integrity_is_pose_recovered(
            visual_integrity=visual_integrity,
            pose_prefilter=candidate.get("posePrefilter"),
            motion_coverage=candidate.get("motionCoverage"),
        )
        if not pose_motion_recovered and not (
            kinematic
            and reason_set
            and reason_set <= SOURCE_CUT_KINEMATIC_SUBJECT_MOTION_REJECTION_REASONS
        ):
            return False
    chunking = candidate.get("chunking") if isinstance(candidate.get("chunking"), dict) else {}
    motion_coverage = candidate.get("motionCoverage")
    phase_metrics = (
        motion_coverage.get("candidateFullRepetitionPhaseCompletenessMetrics")
        if isinstance(motion_coverage, dict)
        else None
    )
    completeness_state = (
        source_window_completeness_state(
            {"candidateFullRepetitionPhaseCompletenessMetrics": phase_metrics}
        )
        if isinstance(phase_metrics, dict)
        else "unknown"
    )
    repairable_partial_cycle = phase_metrics_support_bounded_boundary_repair(phase_metrics)
    frame_motion_reasons = candidate.get("frameMotionRejectionReasons")
    if isinstance(frame_motion_reasons, list) and frame_motion_reasons:
        soft_image_motion_reasons = {
            "source_cut_too_static",
            "source_cut_weak_visual_motion",
        }
        # Image-difference motion can be weak for depth-axis exercises even
        # when tracked pose establishes a complete return cycle. Let exact
        # pose confirmation arbitrate that conflict instead of discarding the
        # candidate before any deterministic attempt is made.
        if not (
            (completeness_state == "complete" or repairable_partial_cycle)
            and set(map(str, frame_motion_reasons)) <= soft_image_motion_reasons
        ):
            return False
    if (isinstance(phase_metrics, dict)
            and phase_metrics_have_resolved_partial_cycle(phase_metrics)
            and not repairable_partial_cycle):
        return False
    if str(chunking.get("strategy") or "") == KINEMATIC_CUT_STRATEGY:
        # Preserve candidates whose pyramid phase signal is too noisy to
        # contradict their kinematic proposal; boundary verification owns those.
        return True
    if isinstance(phase_metrics, dict):
        if ((completeness_state == "partial" and not repairable_partial_cycle)
                or phase_metrics_have_resolved_multiple_cycles(phase_metrics)):
            return False
    return True


def source_cut_confirmation_window_overlap_ratio(
    left: dict[str, Any],
    right: dict[str, Any],
) -> float:
    left_start = parse_optional_float(left.get("startSeconds"))
    left_end = parse_optional_float(left.get("endSeconds"))
    right_start = parse_optional_float(right.get("startSeconds"))
    right_end = parse_optional_float(right.get("endSeconds"))
    if None in {left_start, left_end, right_start, right_end}:
        return 1.0
    intersection = max(0.0, min(left_end, right_end) - max(left_start, right_start))
    union = max(left_end, right_end) - min(left_start, right_start)
    return intersection / max(union, 1e-6)


def source_cut_is_boundary_expansion(
    candidate: dict[str, Any],
    selected: dict[str, Any],
    *,
    tolerance_seconds: float = 0.05,
) -> bool:
    """Return whether a cut only expands one boundary of the selected cut."""

    candidate_start = parse_optional_float(candidate.get("startSeconds"))
    candidate_end = parse_optional_float(candidate.get("endSeconds"))
    selected_start = parse_optional_float(selected.get("startSeconds"))
    selected_end = parse_optional_float(selected.get("endSeconds"))
    if None in {candidate_start, candidate_end, selected_start, selected_end}:
        return False
    contains_selected = (
        candidate_start <= selected_start + tolerance_seconds
        and candidate_end >= selected_end - tolerance_seconds
    )
    shares_one_boundary = (
        abs(candidate_start - selected_start) <= tolerance_seconds
        or abs(candidate_end - selected_end) <= tolerance_seconds
    )
    materially_wider = (
        candidate_start < selected_start - tolerance_seconds
        or candidate_end > selected_end + tolerance_seconds
    )
    return contains_selected and shares_one_boundary and materially_wider


def source_cut_scorecard_rejections_are_completeness_only(row: dict[str, Any]) -> bool:
    """True when every scorecard objection is a completeness/boundary judgment.

    The scorecard reviews sampled frames; its partial-movement and boundary
    verdicts are exactly what the exact pose confirmation measures on the
    whole cut. Identity, equipment, and source-quality rejections stay hard.
    """
    reasons = {str(reason) for reason in row.get("rejectionReasons") or []}
    return bool(reasons) and reasons <= SOURCE_CUT_SCORECARD_COMPLETENESS_ONLY_REJECT_REASONS


def source_cut_scorecard_rejections_are_cycle_boundary_only(
    row: dict[str, Any], exercise_motion_contract: dict[str, Any] | None,
) -> bool:
    """Allow a rejected cyclic cut to reach exact pose and full semantic review only."""
    from .source_evidence import permits_cyclic_phase_order

    reasons = {str(reason) for reason in row.get("rejectionReasons") or []}
    allowed = SOURCE_CUT_SCORECARD_COMPLETENESS_ONLY_REJECT_REASONS | frozenset((
        "source_cut_contract_phase_timing_unresolved",
        "source_cut_contract_phase_sequence_mismatch",
    ))
    confidence = parse_source_cut_scorecard_score(row.get("confidence"))
    return (
        bool(reasons)
        and reasons <= allowed
        and reasons.intersection({
            "source_cut_contract_phase_timing_unresolved",
            "source_cut_contract_phase_sequence_mismatch",
        })
        and str(row.get("identityMatch") or "").casefold() == "match"
        and confidence is not None
        and confidence >= SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITH_CONTRACT
        and permits_cyclic_phase_order(exercise_motion_contract)
    )


def source_cut_scorecard_fallback_candidates(
    payload: dict[str, Any],
    *,
    scorecards: dict[str, dict[str, Any]],
    max_candidates: int = 3,
) -> list[dict[str, Any]]:
    """Fall back to scorecard-disapproved cuts whose only objections are completeness.

    When the scorecard passes no candidate, completeness rejections must not
    dead-end the source: the pose confirmation is the authority on whether a
    complete repetition is present. Only candidates the scorecard still scored
    at or above the selection threshold, with no hard objection, are eligible;
    the confirmation arbitrates each one.
    """
    contract = payload.get("exerciseMotionContract")
    if not isinstance(contract, dict):
        contract = None
    scored: list[tuple[float, str, dict[str, Any]]] = []
    for candidate in payload.get("sourceCutCandidates") or []:
        if not isinstance(candidate, dict):
            continue
        candidate_id = normalize_source_cut_candidate_id(candidate.get("candidateId"))
        row = scorecards.get(candidate_id)
        if not isinstance(row, dict) or bool(row.get("passed")):
            continue
        if not (
            source_cut_scorecard_rejections_are_completeness_only(row)
            or source_cut_scorecard_rejections_are_cycle_boundary_only(row, contract)
        ):
            continue
        score = parse_optional_float(row.get("score"))
        if score is None or score < SOURCE_CUT_MIN_SELECTED_SCORE:
            continue
        if not source_cut_confirmation_candidate_is_eligible(candidate):
            continue
        scored.append((-score, candidate_id or "", candidate))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [candidate for _, _, candidate in scored[:max_candidates]]


def source_cut_semantically_pose_confirmable_candidate_ids(
    scorecards: dict[str, dict[str, Any]],
    *,
    exercise_motion_contract: dict[str, Any] | None = None,
    allow_cycle_boundary_review: bool = False,
) -> set[str]:
    """Require semantic identity and confidence clearance before pose confirmation.

    Exact pose evidence may resolve a high-confidence completeness or boundary
    dispute, but it cannot establish the exercise identity or replace an
    uncertain/low-confidence semantic review.
    """
    confirmable: set[str] = set()
    for candidate_id, row in scorecards.items():
        if not candidate_id or str(row.get("identityMatch") or "").casefold() != "match":
            continue
        confidence = parse_source_cut_scorecard_score(row.get("confidence"))
        if confidence is None or confidence < SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITH_CONTRACT:
            continue
        rejection_reasons = {str(reason) for reason in row.get("rejectionReasons") or []}
        if (
            row.get("passed") is True and not rejection_reasons
        ) or source_cut_scorecard_rejections_are_completeness_only(row):
            confirmable.add(candidate_id)
        elif (
            allow_cycle_boundary_review
            and source_cut_scorecard_rejections_are_cycle_boundary_only(
                row, exercise_motion_contract,
            )
        ):
            confirmable.add(candidate_id)
    return confirmable


def source_cut_deterministic_confirmation_candidates(
    ranking: LoopRanking,
    *,
    max_candidates: int | None = None,
) -> list[dict[str, Any]]:
    payload = ranking.payload if isinstance(ranking.payload, dict) else {}
    scorecards = {
        normalize_source_cut_candidate_id(row.get("id")): row
        for row in payload.get("sourceCutScorecardCandidates") or []
        if isinstance(row, dict)
    }
    selected_id = normalize_source_cut_candidate_id(payload.get("selectedCandidateId"))
    selected_scorecard = payload.get("selectedScorecard")
    if isinstance(selected_scorecard, dict):
        scorecards.setdefault(selected_id, selected_scorecard)
    contract = payload.get("exerciseMotionContract")
    if not isinstance(contract, dict):
        contract = None
    semantic_pose_confirmable_ids = source_cut_semantically_pose_confirmable_candidate_ids(
        scorecards,
        exercise_motion_contract=contract,
        allow_cycle_boundary_review=True,
    )
    all_candidates = [
        candidate
        for candidate in payload.get("sourceCutCandidates") or []
        if isinstance(candidate, dict)
        and source_cut_confirmation_candidate_is_eligible(candidate)
        and normalize_source_cut_candidate_id(candidate.get("candidateId"))
        in semantic_pose_confirmable_ids
    ]
    candidates_by_id = {
        normalize_source_cut_candidate_id(candidate.get("candidateId")): candidate
        for candidate in all_candidates
    }
    selected = candidates_by_id.get(selected_id)
    passed_candidates = [
        candidate
        for candidate in all_candidates
        if bool(
            scorecards.get(
                normalize_source_cut_candidate_id(candidate.get("candidateId")),
                {},
            ).get("passed")
        )
    ]
    if selected is not None and scorecards:
        selected_scorecard = scorecards.get(selected_id)
        if not isinstance(selected_scorecard, dict) or not bool(
            selected_scorecard.get("passed")
        ):
            selected = None
    if selected is None:
        # Deterministic pose can confirm an approved semantic window, but it
        # cannot recover a window explicitly rejected for the wrong movement,
        # missing phases, or bad boundaries. Pose magnitude alone does not
        # establish exercise identity.
        selected = next(iter(passed_candidates), None)
        if selected is None:
            # A scorecard that passes nothing on completeness grounds does not
            # dead-end the source: its disapproved cuts still go to exact pose
            # confirmation, which is the authority on cycle completeness.
            fallback = [
                candidate
                for candidate in source_cut_scorecard_fallback_candidates(payload, scorecards=scorecards)
                if normalize_source_cut_candidate_id(candidate.get("candidateId"))
                in semantic_pose_confirmable_ids
            ]
            return fallback[:SOURCE_CUT_MAX_CONFIRMATION_ATTEMPTS]
        selected_id = normalize_source_cut_candidate_id(selected.get("candidateId"))
    alternatives: list[dict[str, Any]] = []
    seen_windows = {
        (
            round(float(selected.get("startSeconds") or 0.0), 3),
            round(float(selected.get("endSeconds") or 0.0), 3),
        )
    }
    for candidate in all_candidates:
        candidate_id = normalize_source_cut_candidate_id(candidate.get("candidateId"))
        if candidate_id == selected_id:
            continue
        scorecard = scorecards.get(candidate_id)
        if scorecards:
            if isinstance(scorecard, dict):
                if not bool(scorecard.get("passed")) and not source_cut_scorecard_rejections_are_cycle_boundary_only(
                    scorecard, contract,
                ):
                    continue
            elif not source_cut_is_boundary_expansion(candidate, selected):
                continue
        window_key = (
            round(float(candidate.get("startSeconds") or 0.0), 3),
            round(float(candidate.get("endSeconds") or 0.0), 3),
        )
        if window_key in seen_windows:
            continue
        seen_windows.add(window_key)
        alternatives.append(candidate)
    alternatives.sort(
        key=lambda candidate: (
            0
            if bool(
                scorecards.get(
                    normalize_source_cut_candidate_id(candidate.get("candidateId")),
                    {},
                ).get("passed")
            )
            else 1,
            # Boundary repair should make the smallest evidence-preserving
            # expansion first.  Trying the least-overlapping superset can add
            # an earlier/later repetition or reset sequence.
            -source_cut_confirmation_window_overlap_ratio(selected, candidate),
            max(
                0.0,
                float(candidate.get("endSeconds") or 0.0)
                - float(candidate.get("startSeconds") or 0.0),
            ),
            float(candidate.get("startSeconds") or 0.0),
        )
    )
    # Soft eligibility can hide scorecard-unreviewed boundary expansions
    # (for example multi-cycle parents). Exact confirmation owns splitting or
    # rejecting those repairs, so keep a bounded expansion queue.
    repair_expansions: list[dict[str, Any]] = []
    for candidate in payload.get("sourceCutCandidates") or []:
        if not isinstance(candidate, dict):
            continue
        candidate_id = normalize_source_cut_candidate_id(candidate.get("candidateId"))
        if not candidate_id or candidate_id == selected_id:
            continue
        if candidate_id not in semantic_pose_confirmable_ids:
            continue
        if any(
            normalize_source_cut_candidate_id(item.get("candidateId")) == candidate_id
            for item in alternatives
        ):
            continue
        if not source_cut_is_boundary_expansion(candidate, selected):
            continue
        scorecard = scorecards.get(candidate_id)
        if isinstance(scorecard, dict) and not bool(scorecard.get("passed")):
            continue
        window_key = (
            round(float(candidate.get("startSeconds") or 0.0), 3),
            round(float(candidate.get("endSeconds") or 0.0), 3),
        )
        if window_key in seen_windows:
            continue
        seen_windows.add(window_key)
        repair_expansions.append(candidate)
    repair_expansions.sort(
        key=lambda candidate: (
            -source_cut_confirmation_window_overlap_ratio(selected, candidate),
            max(
                0.0,
                float(candidate.get("endSeconds") or 0.0)
                - float(candidate.get("startSeconds") or 0.0),
            ),
            float(candidate.get("startSeconds") or 0.0),
        )
    )
    ordered_candidates = [
        selected,
        *alternatives,
        *repair_expansions[:SOURCE_CUT_MAX_CONFIRMATION_REPAIR_EXPANSIONS],
    ]
    if max_candidates is None:
        return ordered_candidates[:SOURCE_CUT_MAX_CONFIRMATION_ATTEMPTS]
    return ordered_candidates[: max(0, int(max_candidates))]


def baked_source_support_evidence(
    payload: dict[str, Any],
    *,
    evidence_override: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Retain contact evidence across baking and map intervals onto a cut."""
    evidence = evidence_override
    if not isinstance(evidence, dict):
        evidence = payload.get("sourceFootSupportEvidence")
        if isinstance(evidence, dict):
            return evidence
        settings = payload.get("selectedPreviewSettings") or payload.get("bakedPreviewConfiguration") or {}
        evidence = settings.get("sourceFootSupportEvidence")
    if not isinstance(evidence, dict):
        return None
    evidence = copy.deepcopy(evidence)
    frames = [frame for frame in payload.get("frames", []) if not frame.get("syntheticLoopBridge")]
    camera_reference = payload.get("sourcePoseCameraReference") or {}
    timeline_mapping = camera_reference.get("sourceTimelineMapping") if isinstance(camera_reference, dict) else None
    evidence_video_sha = str(evidence.get("sourceVideoSha256") or "").casefold()
    patch_evidence = evidence.get("footPatchEvidence")
    patch_video_sha = str((patch_evidence or {}).get("sourceVideoSha256") or evidence_video_sha).casefold()
    patch_times = (patch_evidence or {}).get("sourceTimesSec")
    if (
        isinstance(timeline_mapping, dict)
        and timeline_mapping.get("schemaVersion") == 1
        and timeline_mapping.get("verified") is True
        and timeline_mapping.get("mappingKind") == "selected_segment_to_parent_source"
    ):
        from .support_contacts import _foot_patch_times_in_parent_clock
        from .contact_exposures import _validated_selected_frame_lineage
        selected_sha = str(timeline_mapping.get("selectedSegmentSha256") or "").casefold()
        parent_sha = str(timeline_mapping.get("parentSourceSha256") or "").casefold()
        valid_patch_times = (
            isinstance(patch_times, list)
            and len(patch_times) >= 2
            and all(parse_optional_float(value) is not None for value in patch_times)
            and all(float(value) >= float(patch_times[index - 1]) for index, value in enumerate(patch_times) if index)
        )
        parent_patch_times = (
            _foot_patch_times_in_parent_clock(evidence, timeline_mapping, patch_times)
            if valid_patch_times else None
        )
        lineage = _validated_selected_frame_lineage(timeline_mapping)
        exact_timeline = (
            len(selected_sha) == 64
            and len(parent_sha) == 64
            and evidence_video_sha in {selected_sha, parent_sha}
            and patch_video_sha == evidence_video_sha
            and valid_patch_times
            and parent_patch_times is not None
            and lineage is not None
            and bool(frames)
        )
        if exact_timeline:
            patch_start = float(parent_patch_times[0])
            patch_end = float(parent_patch_times[-1])
            parent_fps = parse_optional_float(timeline_mapping.get("parentSourceFps"))
            if parent_fps is None or parent_fps <= 0.0:
                exact_timeline = False
        if exact_timeline:
            time_tolerance = 0.500001 / parent_fps + 1e-7
            parent_exposures = {}
            for _, _, parent_index, parent_time in lineage:
                parent_exposures.setdefault(parent_index, set()).add(parent_time)
            all_parent_times = [parent_time for _, _, _, parent_time in lineage]
            native_times = []
            for frame in frames:
                source_time = parse_optional_float(frame.get("sourceTimeSec"))
                source_index = parse_optional_int(frame.get("sourceFrameIndex"))
                if source_time is None:
                    native_times.append(None)
                elif source_index is not None:
                    candidates = parent_exposures.get(source_index) or set()
                    native_times.append(source_time if any(
                        abs(source_time - exposure_time) <= 1e-6 for exposure_time in candidates
                    ) else None)
                else:
                    native_times.append(source_time if any(
                        abs(source_time - exposure_time) <= 1e-6 for exposure_time in all_parent_times
                    ) else None)
            local_denominator = max(1, len(frames) - 1)

            def rebase_contacts_by_time(records: list[Any]) -> list[dict[str, Any]]:
                clipped: list[dict[str, Any]] = []
                for row in records:
                    if not isinstance(row, dict):
                        continue
                    if row.get("supportKind") == "observed_foot_patch":
                        clipped.append(row)
                        continue
                    ratio_start = parse_optional_float(row.get("startRatio"))
                    ratio_end = parse_optional_float(row.get("endRatio"))
                    if ratio_start is None or ratio_end is None or not 0.0 <= ratio_start <= ratio_end <= 1.0:
                        continue
                    contact_start = parse_optional_float(row.get("sourceStartTimeSec"))
                    contact_end = parse_optional_float(row.get("sourceEndTimeSec"))
                    if contact_start is None or contact_end is None or contact_end < contact_start:
                        contact_start = patch_start + ratio_start * (patch_end - patch_start)
                        contact_end = patch_start + ratio_end * (patch_end - patch_start)
                    else:
                        mapped_bounds = _foot_patch_times_in_parent_clock(
                            evidence, timeline_mapping, [contact_start, contact_end],
                        )
                        if mapped_bounds is None:
                            continue
                        contact_start, contact_end = map(float, mapped_bounds)
                    active_indices = [
                        index for index, source_time in enumerate(native_times)
                        if source_time is not None
                        and contact_start - time_tolerance <= source_time <= contact_end + time_tolerance
                    ]
                    if not active_indices:
                        continue
                    local_start, local_end = active_indices[0], active_indices[-1]
                    clipped.append({
                        **row,
                        "startFrame": local_start,
                        "endFrame": local_end,
                        "startRatio": local_start / local_denominator,
                        "endRatio": local_end / local_denominator,
                        "sourceStartTimeSec": contact_start,
                        "sourceEndTimeSec": contact_end,
                    })
                return clipped

            def rebase_timed(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = rebase_contacts_by_time(value)
                    elif key == "footPatchEvidence":
                        # Keep the native observation track intact; only summary intervals are cut-local.
                        continue
                    elif isinstance(value, dict):
                        rebase_timed(value)

            rebase_timed(evidence)
            evidence["previewCrop"] = {
                "sourceStartTimeSec": next((value for value in native_times if value is not None), None),
                "sourceEndTimeSec": next((value for value in reversed(native_times) if value is not None), None),
                "sourceTimelineMapping": "verified_selected_cut_to_parent",
                "selectedFrameClockReceiptSha256": timeline_mapping.get("selectedFrameClockReceiptSha256"),
            }
            return evidence
        if isinstance(timeline_mapping, dict):
            def mark_timed_mapping_unresolved(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = []
                    elif key == "footPatchEvidence":
                        continue
                    elif isinstance(value, dict):
                        mark_timed_mapping_unresolved(value)

            mark_timed_mapping_unresolved(evidence)
            evidence["previewCrop"] = {
                "sourceTimelineMapping": "unresolved",
                "sourceTimelineMappingReason": "contact_evidence_clock_or_video_identity_mismatch",
            }
            return evidence
    count = (payload.get("source") or {}).get("frameCount")
    if frames and isinstance(count, (int, float)) and count > 1:
        start = parse_optional_float(frames[0].get("sourceFrameIndex"))
        end = parse_optional_float(frames[-1].get("sourceFrameIndex"))
        if start is not None and end is not None and end > start:
            first_frame = max(0, min(int(count) - 1, round(start)))
            last_frame = max(first_frame, min(int(count) - 1, round(end)))
            low, high = start / (count - 1), end / (count - 1)

            def rebase_contacts(records: list[Any]) -> list[dict[str, Any]]:
                clipped: list[dict[str, Any]] = []
                for row in records:
                    if not isinstance(row, dict):
                        continue
                    if row.get("supportKind") == "observed_foot_patch":
                        # Patch intervals remain normalized to native patch rows;
                        # the shared source-clock mapper projects them to this cut.
                        clipped.append(row)
                        continue
                    contact_start = parse_optional_float(row.get("startRatio"))
                    contact_end = parse_optional_float(row.get("endRatio"))
                    if contact_start is None:
                        frame_start = parse_optional_float(row.get("startFrame"))
                        contact_start = 0.0 if frame_start is None else frame_start / (count - 1)
                    if contact_end is None:
                        frame_end = parse_optional_float(row.get("endFrame"))
                        contact_end = 1.0 if frame_end is None else frame_end / (count - 1)
                    if contact_end < low or contact_start > high:
                        continue
                    contact_start = max(low, min(high, contact_start))
                    contact_end = max(low, min(high, contact_end))
                    if contact_end < contact_start:
                        continue
                    local_start = (contact_start - low) / (high - low)
                    local_end = (contact_end - low) / (high - low)
                    clipped.append({
                        **row,
                        "startFrame": round(local_start * (last_frame - first_frame)),
                        "endFrame": round(local_end * (last_frame - first_frame)),
                        "startRatio": local_start,
                        "endRatio": local_end,
                    })
                return clipped

            def rebase(node: dict[str, Any]) -> None:
                for key, value in list(node.items()):
                    if key in {"contacts", "supportContacts", "contactIntervals", "footContactCandidates"} and isinstance(value, list):
                        node[key] = rebase_contacts(value)
                    elif key == "footPatchEvidence":
                        # Its states, rays, heel rows, sourceTimesSec and native
                        # contact ratios form one immutable observation track.
                        continue
                    elif isinstance(value, dict):
                        rebase(value)
            rebase(evidence)
    return evidence


def controlled_motion_execution_policy(payload, contract):
    """Resolve declared style and the existing observed horizontal-support style."""
    execution = dict(payload.get('canonicalExecution') or {}) if contract is None else {}
    if (isinstance(contract, dict)
            and contract.get('bilateralExecutionAuthority') == 'structured_definition'):
        from .discovery_contract import normalize_bilateral_execution
        execution = {group: mode for group, mode in normalize_bilateral_execution(
            contract.get('bilateralExecution', {})).items()
            if mode == 'mirrored' or group == 'torso'
            or (group == 'stance' and mode == 'stationary_bilateral')}
    support = (payload.get('sourceFootSupportEvidence') or {}).get('bodySupport') or {}
    observation = support.get('observation') or {}
    if (execution.get('arms') == 'mirrored' and 'torso' not in execution
            and payload.get('renderFloorSource') == 'verified_forefoot_pivots'
            and observation.get('torsoSurface') == 'horizontal'
            and observation.get('upperBack') == 'stationary_support'
            and observation.get('pelvisAndUpperBackSameSurface') is True):
        execution['torso'] = 'support_aligned'
    if ('torso' not in execution
            and any(execution.get(group) == 'mirrored' for group in ('arms', 'legs'))):
        # Mirrored limbs hang from a symmetric torso; only an explicit
        # 'unconstrained' torso (kept above) opts out of sagittal symmetry.
        execution['torso'] = 'sagittal'
    if (execution.get('torso') == 'sagittal' and execution.get('arms') == 'mirrored'
            and execution.get('legs') == 'mirrored'):
        # A supported head or a prescribed head action owns its own direction.
        definition = contract or payload.get('exerciseMotionContract') or {}
        observable = definition.get('observableMotionSpec') or {}
        if ('head' in (support.get('stationaryJoints') or ())
                or observation.get('head') == 'stationary_support'
                or any('head' in (spec.get('primaryMovingRegions') or ())
                       for spec in (definition, observable) if isinstance(spec, dict))):
            execution['head'] = 'unconstrained'
    return execution


def body_span_for_points(points: list[list[float]]) -> float:
    axis_ranges = [
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    ]
    return math.sqrt(sum(axis_range * axis_range for axis_range in axis_ranges))


SOURCE_POSE_SUPPORT_EVIDENCE_POLICY_VERSION = 3
# A full-sole ground contact that never lifts can still be classified
# "unknown" by the image-space patch tracker when perspective inflates its
# anchor spread past the per-foot threshold (measured: a foot planted within
# 2.1cm in world space produced a 0.013 spread against a 0.005 floor). The
# registered source pose reference observes that same joint independently in
# world space; when it confirms the joint stays within the established
# endpoint-displacement body ratio across the episode, the episode is
# stationary for anchoring. A sliding foot fails this check because the
# reference sees it travel.
SOURCE_REFERENCE_STATIONARITY_BODY_RATIO = SOURCE_POSE_SUPPORT_STATIONARY_ENDPOINT_RATIO_THRESHOLD
SOURCE_REFERENCE_CONTIGUOUS_GAP_RATIO = 0.10
SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MULTIPLIER = 1.5
SOURCE_CONFIRMED_SUPPORT_OUTPUT_SOURCE_MARGIN_RATIO = 0.01


def motion_frames_from_export_payload(export_payload: dict[str, Any]) -> list[dict[str, Any]]:
    frames_value = export_payload.get("frames")
    if not isinstance(frames_value, list):
        return []
    frames = [
        frame
        for frame in frames_value
        if isinstance(frame, dict) and not bool(frame.get("syntheticLoopBridge"))
    ]
    if frames:
        return frames
    return [frame for frame in frames_value if isinstance(frame, dict)]


def _reference_confirms_stationary_ankle(
    source_pose_reference: dict[str, Any] | None,
    joint_name: str,
    start_ratio: float,
    end_ratio: float,
) -> bool:
    """True when the source pose reference shows the joint staying planted.

    The reference and the episode live in the same source-window fraction
    space, so no time remapping is needed. Displacement is measured against
    the reference's own body scale so image/world coordinate conventions do
    not matter.
    """
    if not isinstance(source_pose_reference, dict):
        return False
    pose = source_pose_reference.get("pose") or source_pose_reference
    frames = pose.get("frames") or []
    if len(frames) < 3:
        return False
    ankle_name = joint_name.removesuffix("_foot") + "_ankle"
    scale_joints = [
        name for name in ("left_ankle", "right_ankle", "left_knee", "right_knee",
                          "left_hip", "right_hip", "left_shoulder", "right_shoulder")
        if name in frames[0].get("joints", {})
    ]
    if ankle_name not in frames[0].get("joints", {}) or len(scale_joints) < 2:
        return False
    start_index = max(0, round(start_ratio * (len(frames) - 1)))
    end_index = min(len(frames) - 1, round(end_ratio * (len(frames) - 1)))
    samples = []
    scales = []
    for frame in frames[start_index:end_index + 1]:
        joints = frame.get("joints") or {}
        point = joints.get(ankle_name)
        if not is_point3(point):
            continue
        samples.append([float(value) for value in point[:3]])
        available = [joints[name] for name in scale_joints if is_point3(joints.get(name))]
        if len(available) >= 2:
            pairwise = [
                math.dist(
                    [float(value) for value in available[i][:3]],
                    [float(value) for value in available[j][:3]],
                )
                for i in range(len(available)) for j in range(i + 1, len(available))
            ]
            scales.append(max(pairwise))
    if len(samples) < 3 or not scales:
        return False
    scale = statistics.median(scales)
    if scale <= 1e-6:
        return False
    origin = samples[0]
    return max(math.dist(point, origin) for point in samples) / scale <= SOURCE_REFERENCE_STATIONARITY_BODY_RATIO


def _source_foot_patch_state_track(
    source_support_evidence: dict[str, Any] | None,
    joint_name: str,
    frame_count: int,
) -> tuple[list[str], list[int]] | None:
    """Map observed foot-patch states and release epochs onto motion frames."""
    if frame_count <= 0:
        return None
    side = str(joint_name).split("_", 1)[0]
    if side not in {"left", "right"} or not str(joint_name).endswith(
        ("_foot", "_ankle", "_heel")
    ):
        return None
    patch = (source_support_evidence or {}).get("footPatchEvidence") or {}
    foot = (patch.get("feet") or {}).get(side)
    states = foot.get("states") if isinstance(foot, dict) else None
    if not isinstance(states, (list, tuple)) or not states:
        return None
    state_count = len(states)
    state_track = []
    for frame_index in range(frame_count):
        state_index = (
            0
            if frame_count == 1 or state_count == 1
            else round(frame_index * (state_count - 1) / (frame_count - 1))
        )
        state_track.append(str(states[state_index] or "unknown").casefold())
    epoch = 0
    previous_airborne = False
    epochs = []
    for state in state_track:
        airborne = state == "airborne"
        if airborne and not previous_airborne:
            epoch += 1
        epochs.append(epoch)
        previous_airborne = airborne
    return state_track, epochs


def _scope_contacts_to_observed_airborne_epochs(
    intervals: list[dict[str, Any]],
    source_support_evidence: dict[str, Any] | None,
    frame_count: int,
) -> list[dict[str, Any]]:
    """Split foot contacts at observed flight and keep each stance in its epoch.

    Unknown patch frames remain part of independently confirmed support. Only
    explicit airborne observations split or contradict a foot contact.
    """
    scoped_intervals: list[dict[str, Any]] = []
    for interval in intervals:
        joint_name = str(interval.get("jointName") or "")
        state_track = _source_foot_patch_state_track(
            source_support_evidence, joint_name, frame_count
        )
        if state_track is None:
            scoped_intervals.append(interval)
            continue
        states, epochs = state_track
        start = max(0, min(frame_count - 1, int(interval.get("startFrame", 0))))
        end = max(start, min(frame_count - 1, int(interval.get("endFrame", frame_count - 1))))
        segment_start = None
        segment_epoch = None
        for frame_index in range(start, end + 2):
            in_contact = frame_index <= end and states[frame_index] != "airborne"
            epoch = epochs[frame_index] if frame_index <= end else None
            if in_contact and segment_start is None:
                segment_start = frame_index
                segment_epoch = epoch
            if in_contact and epoch == segment_epoch:
                continue
            if segment_start is not None:
                segment_end = frame_index - 1
                scoped = {
                    **interval,
                    "startFrame": segment_start,
                    "endFrame": segment_end,
                    "airborneEpoch": segment_epoch,
                }
                if frame_count > 1:
                    scoped["startRatio"] = segment_start / (frame_count - 1)
                    scoped["endRatio"] = segment_end / (frame_count - 1)
                scoped_intervals.append(scoped)
                segment_start = None
                segment_epoch = None
            if in_contact:
                segment_start = frame_index
                segment_epoch = epoch
    return scoped_intervals


def _resolve_unknown_contact_motion(
    intervals: list[dict[str, Any]],
    source_pose_reference: dict[str, Any] | None,
    frame_count: int,
) -> list[dict[str, Any]]:
    """Upgrade full-sole zero-lift "unknown" episodes the reference confirms.

    Only classification confidence changes: a foot that stayed full-sole with
    zero lift and whose world-space reference trajectory is stationary is the
    same physical contact as an explicitly "stationary" episode, so it may
    share that episode's anchor identity when they are contiguous.
    """
    if source_pose_reference is None or frame_count <= 1:
        return intervals

    def ratio(interval, key):
        bound = float(interval[key]) / (frame_count - 1)
        return max(0.0, min(1.0, bound))

    stationary_by_joint: dict[str, dict[str, Any]] = {}
    for interval in intervals:
        joint_name = str(interval.get("jointName") or "")
        lift_ratio = parse_optional_float(interval.get("minimumLiftRatio"))
        if (str(interval.get("contactMotion") or "").casefold() == "unknown"
                and str(interval.get("contactState") or "").casefold() == "full_sole"
                and lift_ratio is not None and lift_ratio <= 1e-9
                and _reference_confirms_stationary_ankle(
                    source_pose_reference, joint_name,
                    ratio(interval, "startFrame"), ratio(interval, "endFrame"),
                )):
            interval["contactMotion"] = "stationary"
    # A stationary episode contiguous with an already-stationary same-joint
    # episode is the same stance: share the anchor so the whole span locks to
    # one observed surface point instead of freezing its own drifted start.
    for interval in sorted(
        [i for i in intervals if str(i.get("contactMotion") or "").casefold() == "stationary"],
        key=lambda i: int(i.get("startFrame") or 0),
    ):
        joint_name = str(interval.get("jointName") or "")
        group = interval.get("anchorGroupId")
        if group is None and joint_name in stationary_by_joint:
            previous = stationary_by_joint[joint_name]
            gap_frames = (int(interval.get("startFrame") or 0)
                          - int(previous.get("endFrame") or 0))
            if (0 <= gap_frames <= SOURCE_REFERENCE_CONTIGUOUS_GAP_RATIO * (frame_count - 1)
                    and interval.get("airborneEpoch") == previous.get("airborneEpoch")
                    and interval.get("contactState") == previous.get("contactState")):
                interval["anchorGroupId"] = previous.get("anchorGroupId")
        if interval.get("anchorGroupId") is not None:
            stationary_by_joint[joint_name] = interval
    return intervals


def source_contact_intervals_from_evidence(
    source_support_evidence: dict[str, Any] | None,
    *,
    frame_count: int,
    source_pose_reference: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Normalize source support evidence into frame-bounded contact intervals.

    The generic ``contacts`` form supports changing contacts and non-foot
    supports. The legacy feet evidence remains supported as a full-clip
    interval, so existing source analysis does not need exercise-specific
    special cases.
    """
    if not isinstance(source_support_evidence, dict) or frame_count <= 0:
        return []
    intervals: list[dict[str, Any]] = []
    from .contact_exposures import contact_frame_bounds
    from .support_contacts import motion_support_contacts
    contact_records = motion_support_contacts(source_support_evidence)
    # Mapped patch-state runs are authoritative, including unknown endpoints.
    # Do not let legacy continuous-support summaries expand them to full clip.
    patch_timing_authoritative = bool(
        (source_support_evidence.get("footPatchEvidence") or {}).get("available") is True
        or source_support_evidence.get("_fitFrameStateIndices") is not None
        or any(contact.get("_fitFrameBounds") is not None
               or contact.get("_fitFrameRuns") is not None
               for contact in contact_records)
    )
    if contact_records:
        for contact in contact_records:
            if not isinstance(contact, dict):
                continue
            joint_name = str(contact.get("jointName") or "").strip()
            if not joint_name:
                continue
            try:
                start_frame, end_frame = contact_frame_bounds(contact, frame_count)
                if not (0 <= start_frame <= end_frame < frame_count):
                    continue
                confidence = max(0.0, min(1.0, float(contact.get("confidence", 1.0))))
            except (TypeError, ValueError):
                continue
            if end_frame < start_frame or confidence <= 0.0:
                continue
            intervals.append(
                {
                    "jointName": joint_name,
                    "startFrame": start_frame,
                    "endFrame": end_frame,
                    "confidence": confidence,
                    "supportKind": str(contact.get("supportKind") or "contact"),
                    "surfaceKind": contact.get("surfaceKind"),
                    "medianLocalRangeRatio": contact.get("medianLocalRangeRatio"),
                    "verticalOnly": bool(contact.get("verticalOnly")),
                    # Preserve the producer's explicit height authority so the
                    # stationarity gate and the pinning repair can tell an
                    # observed world height from an unresolved one.
                    "worldHeightResolved": contact.get("worldHeightResolved"),
                    "source": contact.get("source"),
                    "contactMotion": contact.get("contactMotion"),
                    "allowSliding": bool(contact.get("allowSliding")),
                    "contactState": contact.get("contactState"),
                    "minimumLiftRatio": parse_optional_float(contact.get("minimumLiftRatio")),
                    "anchorGroupId": contact.get("anchorGroupId"),
                }
            )
    feet = source_support_evidence.get("feet")
    from .support_contacts import has_continuous_ankle_support
    continuous_foot_joints: set[str] = set()
    if isinstance(feet, dict) and not patch_timing_authoritative:
        for side in ("left", "right"):
            foot = feet.get(side)
            if not isinstance(foot, dict) or not has_continuous_ankle_support(source_support_evidence, side):
                continue
            joint_name = str(foot.get("jointName") or f"{side}_ankle")
            continuous_foot_joints.add(joint_name)
            # The robust whole-clip measurement is stronger evidence than the
            # rolling contact detector.  The latter intentionally misses noisy
            # edge samples, which must not shrink a confirmed continuous stance
            # and leave foot drift at the beginning or end unvalidated.
            intervals = [
                interval
                for interval in intervals
                if interval["jointName"] != joint_name
            ]
            try:
                confidence = max(0.0, min(1.0, float(foot.get("confidence", 1.0))))
            except (TypeError, ValueError):
                confidence = 1.0
            intervals.append(
                {
                    "jointName": joint_name,
                    "startFrame": 0,
                    "endFrame": frame_count - 1,
                    "confidence": confidence,
                    "supportKind": "foot",
                }
            )
    # Confirmed body-support tracks can provide stronger full-clip foot
    # stationarity than the sparse per-frame contact detector. Keep these
    # constraints in the correction path as well as the final geometry gate;
    # otherwise a foot can be correctly classified as stationary yet never
    # receive a correction outside its detected contact sub-intervals.
    body_support = source_support_evidence.get("bodySupport")
    if (
        isinstance(body_support, dict)
        and body_support.get("required")
        and body_support.get("status") == "confirmed"
        and not patch_timing_authoritative
    ):
        stationary_joints = body_support.get("stationaryJoints")
        if isinstance(stationary_joints, list):
            for value in stationary_joints:
                joint_name = str(value or "").strip()
                if not joint_name.endswith(("_foot", "_ankle")):
                    continue
                continuous_foot_joints.add(joint_name)
                intervals = [
                    interval for interval in intervals
                    if interval["jointName"] != joint_name
                ]
                intervals.append({
                    "jointName": joint_name,
                    "startFrame": 0,
                    "endFrame": frame_count - 1,
                    "confidence": 1.0,
                    "supportKind": (
                        "observed_foot_patch"
                        if source_support_evidence.get("sharedSupportPlaneY") is not None
                        else "foot"
                    ),
                    "surfaceKind": (
                        "ground"
                        if source_support_evidence.get("sharedSupportPlaneY") is not None
                        else None
                    ),
                    "contactState": "full_sole",
                    "contactMotion": "stationary",
                    "verticalOnly": False,
                })
    if continuous_foot_joints:
        # One continuously planted foot fully determines the per-frame rigid
        # root correction. Intermittent contacts from another foot must not
        # pull that shared translation toward a competing temporary anchor.
        intervals = [
            interval
            for interval in intervals
            if str(interval.get("supportKind") or "contact") != "foot"
            or str(interval.get("jointName") or "") in continuous_foot_joints
        ]
    intervals = _scope_contacts_to_observed_airborne_epochs(
        intervals,
        source_support_evidence,
        frame_count,
    )
    return _resolve_unknown_contact_motion(intervals, source_pose_reference, frame_count)


def _fixed_rig_reproduction_error(
    payload: dict[str, Any], frames: list[dict[str, Any]],
) -> float:
    """Max pose mismatch between the shipped rig sample and the keyframe joints.

    The playback validator samples the rig through ``_native_sampling_rig``,
    which attaches the top-level native foot geometry/scale authority. Comparing
    a sample of the bare rig both misses that authority and (for a v2 native
    contact track) raises before it can answer, so a *valid* correction was
    rejected. Use the same sampling view the renderer uses.
    """
    import numpy as np
    from .rig_sampling import sample_rig, _native_sampling_rig

    rig = payload.get("fixedRig")
    if not isinstance(rig, dict):
        return 0.0
    names = list(rig["jointNames"])
    expected = np.asarray(
        [[frame["joints"][name] for name in names] for frame in frames], dtype=float
    )
    try:
        sampled = sample_rig(
            _native_sampling_rig(payload), np.arange(len(frames), dtype=float)
        )
    except (KeyError, TypeError, ValueError, IndexError):
        return math.inf
    return float(np.max(np.abs(sampled - expected), initial=0.0))


def _material_local_side_axes(
    rig: dict[str, Any], side_key: str, count: int,
) -> "Any | None":
    """Per-frame local side axis that ``material_axes`` transports for a foot.

    ``native_material_frames.material_axes`` expresses the immutable reference
    material side in the *reference* foot frame, then transports it by the
    current foot world rotation. Reproducing that local axis here lets the
    encoder choose the full foot roll instead of discarding it. Stationary
    episodes override the local axis with their frozen value, exactly as the
    sampler does. Returns ``None`` when the binding is absent or malformed so
    callers fall back to the minimum-twist encoding.
    """
    import numpy as np

    binding = rig.get("materialFrames")
    if not isinstance(binding, dict) or binding.get("version") != 1:
        return None
    reference_sides = binding.get("referenceBoneSides")
    reference = binding.get("referenceCoordinates")
    if (not isinstance(reference_sides, dict) or side_key not in reference_sides
            or reference is None):
        return None
    try:
        from .material_axes import world_rotations

        reference = np.asarray(reference, dtype=float)
        sampled = np.asarray(reference_sides[side_key], dtype=float)
        if reference.shape[0] != count or sampled.shape != (count, 3):
            return None
        foot = list(rig["jointNames"]).index(side_key.split("->")[1])
        reference_world = world_rotations(rig, reference)[foot]
        local = np.einsum("fji,fj->fi", reference_world, sampled)
    except (KeyError, ValueError, IndexError, TypeError):
        return None
    for episode in (binding.get("stationaryLocalBindings") or {}).get(side_key, []):
        axis = np.asarray(episode.get("localSideAxis"), dtype=float)
        start, end = int(episode["startFrame"]), int(episode["endFrame"])
        for index in episode.get("activeFrames") or []:
            if start <= index <= end:
                local[index] = axis
    return local


def _material_side_targets(
    side_key: str, frames: list[dict[str, Any]], local: "Any", stored_world: "Any",
) -> "Any | None":
    """World-space foot material side targets for roll-preserving re-encoding.

    Prefers the serialized ``shoeOrientation`` proof shipped with the frame.
    When that is absent, transports the immutable reference material axis by the
    stored foot world rotation (what ``material_axes`` produced before this
    re-encode), so the verified original roll is preserved either way.
    """
    import numpy as np

    count = len(frames)
    side = side_key.split("_")[0]
    try:
        targets = np.asarray(
            [frame["shoeOrientation"][side]["side"] for frame in frames], dtype=float)
        if targets.shape != (count, 3):
            targets = None
    except (KeyError, TypeError, IndexError):
        targets = None
    if targets is None:
        if stored_world is None:
            return None
        bone = np.array([0.0, 1.0, 0.0])
        projected = local - bone * np.sum(local * bone, axis=1, keepdims=True)
        length = np.linalg.norm(projected, axis=1)
        if np.any(length < 1e-9):
            return None
        targets = np.einsum("fij,fj->fi", stored_world, projected / length[:, None])
    return targets


def _material_roll_rotation(
    directions: "Any", local: "Any", targets: "Any",
) -> "Any | None":
    """Full rotation mapping bone ``+y``->direction and local side->target side.

    Both orthonormal frames are built directly from the observed pairs, so the
    result is a proper rotation with no minimum-twist ambiguity (and therefore
    no discarded roll). A degenerate pair returns ``None`` for a fallback.
    """
    import numpy as np
    from scipy.spatial.transform import Rotation

    bone = np.array([0.0, 1.0, 0.0])
    local = local - bone * np.sum(local * bone, axis=1, keepdims=True)
    local_length = np.linalg.norm(local, axis=1)
    targets = targets - directions * np.sum(targets * directions, axis=1, keepdims=True)
    target_length = np.linalg.norm(targets, axis=1)
    if np.any(local_length < 1e-9) or np.any(target_length < 1e-9):
        return None
    local = local / local_length[:, None]
    targets = targets / target_length[:, None]
    bone_axis = np.broadcast_to(bone, directions.shape)
    local_basis = np.stack([bone_axis, local, np.cross(bone_axis, local)], axis=2)
    target_basis = np.stack([directions, targets, np.cross(directions, targets)], axis=2)
    matrices = np.einsum("fij,fkj->fik", target_basis, local_basis)
    return Rotation.from_matrix(matrices)


def _encode_rotation_joints_from_frames(
    rig: dict[str, Any], coordinates: "Any", frames: list[dict[str, Any]],
    *, bone_names: "set[str] | None" = None, all_bones: bool = False,
) -> None:
    """Re-derive local rotations so FK reproduces the corrected joints.

    A non-rigid correction (swing-clearance leg solve, spine axis clamp) moves
    joints without a rigid body shift, so only updating the root translation
    leaves stale rotations and the rig would no longer reproduce the shipped
    keyframes. A bone whose offset is ``[0, length, 0]`` is oriented by a
    rotation taking +y to the target bone direction expressed in the parent
    frame. Foot bones additionally keep their full material roll: the rotation
    is constrained by the serialized ``shoeOrientation`` side axis (or the
    stored foot material axis when that proof is absent) instead of collapsing
    to the minimum-twist frame, whose discarded roll tilts the physical sole
    cage through the floor. Fixed socket joints (hip/collar) and the root keep
    their stored orientation.
    """
    import numpy as np
    from scipy.spatial.transform import Rotation
    from .fit_geometry import transported_bone_rotations

    names = list(rig["jointNames"])
    parents = list(rig["parents"])
    offsets = np.asarray(rig["offsets"], dtype=float)
    rotation_names = list(rig["rotationJointNames"])
    slot_of = {names.index(name): 3 + 3 * index
               for index, name in enumerate(rotation_names)}
    order = list(rig.get("order") or range(len(names)))
    count = len(frames)
    identity = np.tile(np.eye(3), (count, 1, 1))
    world: dict[int, "Any"] = {}
    for joint in order:
        local = (Rotation.from_rotvec(coordinates[:, slot_of[joint]:slot_of[joint] + 3])
                 .as_matrix() if joint in slot_of else identity)
        parent = parents[joint]
        world[joint] = local if parent < 0 else world[parent] @ local
    if bone_names is not None:
        encoded_names: "set[str] | None" = set(bone_names)
    elif all_bones:
        # Every axial (offset ``+y``) bone can be re-derived the same way. The
        # offset/rotation-slot guards below still exclude the fixed hip/collar
        # sockets and the root, which keep their stored orientation.
        encoded_names = None
    else:
        encoded_names = {
            "left_knee", "left_ankle", "left_foot",
            "right_knee", "right_ankle", "right_foot",
        }
    # Foot bones carry an immutable material side binding; re-deriving them with
    # a bare minimum-twist frame would lose the observed roll.
    binding = rig.get("materialFrames")
    material_children: dict[str, str] = {}
    if isinstance(binding, dict) and binding.get("version") == 1:
        material_children = {
            key.split("->")[1]: key
            for key in (binding.get("referenceBoneSides") or {})
            if isinstance(key, str) and "->" in key
        }
    for joint in order:
        if encoded_names is not None and names[joint] not in encoded_names:
            continue
        if joint not in slot_of:
            continue
        parent = parents[joint]
        if parent < 0:
            continue
        offset = offsets[joint]
        if abs(offset[0]) > 1e-9 or abs(offset[2]) > 1e-9:
            continue
        target = np.asarray(
            [frame["joints"][names[joint]] for frame in frames], dtype=float
        )
        parent_target = np.asarray(
            [frame["joints"][names[parent]] for frame in frames], dtype=float
        )
        delta_world = target - parent_target
        # Express the world-space bone vector in the parent frame.
        local_delta = np.einsum("fik,fi->fk", world[parent], delta_world)
        rotation = transported_bone_rotations(local_delta)
        material_key = material_children.get(names[joint])
        if material_key is not None:
            directions = delta_world / np.maximum(
                np.linalg.norm(delta_world, axis=1, keepdims=True), 1e-12)
            local_axes = _material_local_side_axes(rig, material_key, count)
            if local_axes is not None:
                targets = _material_side_targets(
                    material_key, frames, local_axes, world[joint])
                if targets is not None:
                    world_roll = _material_roll_rotation(
                        directions, local_axes, targets)
                    if world_roll is not None:
                        # The roll is reconstructed in world space; express it
                        # in the parent frame like the minimum-twist rotation so
                        # ``world[parent] @ local`` reproduces it downstream.
                        local_matrix = np.einsum(
                            "fji,fjk->fik", world[parent], world_roll.as_matrix())
                        rotation = Rotation.from_matrix(local_matrix)
        coordinates[:, slot_of[joint]:slot_of[joint] + 3] = rotation.as_rotvec()
        world[joint] = world[parent] @ rotation.as_matrix()


def _resync_fixed_rig_with_corrected_frames(
    payload: dict[str, Any], frames: list[dict[str, Any]],
    yaws: list[float] | None, *, baseline_error: float = 0.0,
    reencode_all_bones: bool = False, reencode_bones: "set[str] | None" = None,
    force_reencode: bool = False, tolerance_meters: float | None = None,
) -> bool:
    """Synchronize ``payload['fixedRig']`` with the corrected keyframe joints.

    Updates the root translation (and world yaw), refreshes the corrected bone
    rotations (leg chain only by default; ``reencode_bones``/``reencode_all_bones``
    let a caller re-derive exactly the bones a non-leg edit moved), keeps native
    contact-track directions consistent, and verifies the result with the exact
    sampling view the renderer validates against. ``force_reencode`` bypasses the
    "root shift already reproduces" shortcut and ``tolerance_meters`` overrides
    the reproduction tolerance (used by fail-closed callers).
    """
    import numpy as np
    from scipy.spatial.transform import Rotation

    rig = payload["fixedRig"]
    coordinates = np.asarray(rig["coordinates"], dtype=float).copy()
    root = rig["jointNames"][rig["parents"].index(-1)]
    coordinates[:, :3] = [frame["joints"][root] for frame in frames]
    if yaws is not None:
        slot = 3 + 3 * rig["rotationJointNames"].index(root)
        world_yaw = Rotation.from_rotvec([[0.0, yaw, 0.0] for yaw in yaws])
        coordinates[:, slot:slot + 3] = (
            world_yaw * Rotation.from_rotvec(coordinates[:, slot:slot + 3])
        ).as_rotvec()
    rig["coordinates"] = coordinates.tolist()
    tracks = rig.get("contactFootTracks") or {}
    native = tracks.get("version") == 2
    for side in ("left", "right"):
        track = tracks.get(side)
        if track is None:
            continue
        toes = np.asarray([frame["joints"][f"{side}_foot"] for frame in frames])
        ankles = np.asarray([frame["joints"][f"{side}_ankle"] for frame in frames])
        vectors = toes - ankles
        lengths = np.linalg.norm(vectors, axis=1)
        directions = vectors / np.maximum(lengths[:, None], 1e-12)
        track["directions"] = directions.tolist()
        if not native:
            # Legacy v1 tracks store an explicit toe track; v2 native tracks
            # carry a strict key set and derive the toe from the rig skeleton.
            track["toes"] = toes.tolist()
    # A rigid (or per-frame whole-body) shift is fully representable by the root
    # track, so prefer the stored leg rotations unchanged and only re-derive them
    # when a non-rigid limb edit actually broke reproduction.
    tolerance = (float(tolerance_meters) if tolerance_meters is not None
                 else max(float(baseline_error), 1e-6) + 1e-6)
    if not force_reencode and _fixed_rig_reproduction_error(payload, frames) <= tolerance:
        return True
    coordinates = np.asarray(rig["coordinates"], dtype=float).copy()
    _encode_rotation_joints_from_frames(
        rig, coordinates, frames,
        bone_names=reencode_bones, all_bones=reencode_all_bones,
    )
    rig["coordinates"] = coordinates.tolist()
    return _fixed_rig_reproduction_error(payload, frames) <= tolerance


def body_span_for_frame(frame: dict[str, Any]) -> float:
    joints = frame.get("joints")
    if not isinstance(joints, dict):
        return 0.0
    points = [
        point3_to_float_list(point)
        for point in joints.values()
        if is_point3(point)
    ]
    return body_span_for_points(points) if points else 0.0


def first_bool(*values: Any) -> bool | None:
    for value in values:
        parsed = parse_optional_bool(value)
        if parsed is not None:
            return parsed
    return None


def optional_float_or_default(value: Any, default: float) -> float:
    parsed = parse_optional_float(value)
    return default if parsed is None else parsed


def cut_candidate_attachment_prompt_lines(candidates: list[SourceCutCandidate]) -> list[str]:
    lines: list[str] = []
    attachment_index = 1
    for candidate in candidates:
        sheet_count = max(1, len(candidate.frame_paths))
        boundary_paths = [Path(path) for path in candidate.boundary_audit_frame_paths]
        embedded_audit_count = 0
        for index, boundary_path in enumerate(boundary_paths):
            if index >= len(candidate.frame_paths) or Path(candidate.frame_paths[index]) != boundary_path:
                break
            embedded_audit_count += 1
        if embedded_audit_count:
            chronological_count = max(0, sheet_count - embedded_audit_count)
            chronological_start = attachment_index + embedded_audit_count
            chronological_end = attachment_index + sheet_count - 1
            audit_label = (
                "start and finish boundary audit sheets"
                if embedded_audit_count >= 2
                else "a start boundary audit sheet"
            )
            chronological_label = (
                f"attachments {chronological_start}-{chronological_end} are the full chronological sheets"
                if chronological_count > 1
                else f"attachment {chronological_start} is the full chronological sheet"
                if chronological_count == 1
                else "no full chronological sheet is attached"
            )
            sheet_label = f"the first {embedded_audit_count} attachment(s) are {audit_label}; {chronological_label}"
        elif sheet_count == 1:
            sheet_label = f"attachment {attachment_index} is the full chronological sheet"
        else:
            sheet_label = f"attachments {attachment_index}-{attachment_index + sheet_count - 1} are the full chronological sheets"
        lines.append(
            f"- Candidate {candidate.candidate_id}: {candidate.window.start_seconds:.2f}s "
            f"to {candidate.window.end_seconds:.2f}s; {sheet_label}."
        )
        attachment_index += sheet_count
    return lines


def movement_topology_from_contract(contract: dict[str, Any] | None) -> dict[str, Any] | None:
    if (isinstance(contract, dict) and contract.get("completionMode") == "alternating_pair"
            and contract.get("requiredPhasesAuthority") == "contract_proposal"
            and not ((contract.get("motionContext") or {}).get("exerciseDefinition") or {}).get("requiredPhases")):
        return None
    prompt_contract = exercise_motion_contract_for_prompt(contract)
    contract_payload = prompt_contract if isinstance(prompt_contract, dict) else contract
    if not isinstance(contract_payload, dict):
        return None
    topology = contract_payload.get("movementTopology")
    if not isinstance(topology, dict):
        if str(contract_payload.get("actionDefinitionStatus") or "").casefold() == "uncertain":
            return None
        defining_action = str(contract_payload.get("definingAction") or "").strip()
        required_phases = contract_payload.get("requiredPhases")
        required_phases = required_phases if isinstance(required_phases, list) else []
        if not required_phases:
            return None
        topology = {
            "schemaVersion": 1,
            "completionMode": contract_payload.get("completionMode"),
            "startState": {"id": "start_state", "label": "unspecified"},
            "phases": [
                {"id": f"phase_{index + 1:02d}", "label": str(label)}
                for index, label in enumerate(required_phases)
                if isinstance(label, str) and label.strip()
            ],
            "endState": {"id": "end_state", "label": "unspecified"},
            "endpointEvidenceRequired": False,
        }
    start_state = topology.get("startState")
    end_state = topology.get("endState")
    phases = topology.get("phases")
    if not isinstance(start_state, dict) or not isinstance(end_state, dict) or not isinstance(phases, list):
        return None
    normalized_phases = [
        {"id": str(phase.get("id") or "").strip(), "label": str(phase.get("label") or "").strip()}
        for phase in phases
        if isinstance(phase, dict)
    ]
    if (
        (topology.get("endpointEvidenceRequired", True) and not str(start_state.get("label") or "").strip())
        or (topology.get("endpointEvidenceRequired", True) and not str(end_state.get("label") or "").strip())
        or not normalized_phases
        or any(not phase["id"] or not phase["label"] for phase in normalized_phases)
    ):
        return None
    authority_payload = contract if isinstance(contract, dict) else contract_payload
    explicit_phase_hard_gate = parse_optional_bool(authority_payload.get("phaseEvidenceHardGate"))
    contract_source = str(authority_payload.get("source") or "").strip().lower()
    contract_status = str(authority_payload.get("status") or "").strip().lower()
    contract_generation_status = str(
        authority_payload.get("exerciseMotionContractStatus") or ""
    ).strip().lower()
    generation_failed = contract_status == "failed" or contract_generation_status == "generation_failed"
    llm_authored = (
        contract_source in {"llm", "bake_and_rank_llm"}
        or bool(authority_payload.get("model") or authority_payload.get("generationMode"))
    )
    generated_without_authority = contract_status in {"generated", "draft", "provisional"}
    if generation_failed:
        # A rejected draft may remain useful as advisory prose, but by
        # definition it never acquired schema authority. In particular, its
        # generated phase ids must not override a positive visual judgment.
        phase_evidence_hard_gate = False
    else:
        trusted_definition = exercise_motion_action_definition_is_trusted(authority_payload)
        phase_evidence_hard_gate = (
            True if trusted_definition else
            explicit_phase_hard_gate if explicit_phase_hard_gate is not None else
            not (llm_authored or generated_without_authority)
        )
    return {
        "schemaVersion": 1,
        "completionMode": str(topology.get("completionMode") or "").strip(),
        # Generated phases require review evidence, but only a trusted definition
        # can make their absence a hard source rejection.
        "phaseEvidenceHardGate": phase_evidence_hard_gate,
        "boundaryStateHardGate": False,
        "endpointEvidenceRequired": topology.get("endpointEvidenceRequired", True),
        "actionPhaseEvidenceRequired": True,
        "actionDefinitionTrusted": exercise_motion_action_definition_is_trusted(authority_payload),
        "startState": {"id": "start_state", "label": str(start_state.get("label")).strip()},
        "phases": normalized_phases,
        "endState": {"id": "end_state", "label": str(end_state.get("label")).strip()},
    }


def movement_topology_accepts_ongoing_action_interval(movement_topology: dict[str, Any] | None) -> bool:
    if not isinstance(movement_topology, dict):
        return False
    completion_mode = slugify(str(movement_topology.get("completionMode") or "")).replace("-", "_")
    return completion_mode in {
        "active_travel",
        "representative_cycle",
        "stable_hold",
    }


def movement_topology_evidence_prompt(
    contract: dict[str, Any] | None,
    *,
    source_reference_context: dict[str, Any] | None = None,
) -> str:
    topology = movement_topology_from_contract(contract)
    if topology is None:
        return ""
    action_text = str(contract.get("definingAction") or "").strip() if isinstance(contract, dict) else ""
    action_context = ""
    if action_text:
        if isinstance(source_reference_context, dict):
            prefix = "Authenticated source defining action: "
        else:
            prefix = (
                "Trusted target defining action: "
                if exercise_motion_action_definition_is_trusted(contract)
                else "Provisional action proposal; target definition remains unresolved: "
            )
        action_context = prefix + action_text + "\n"
    if movement_topology_accepts_ongoing_action_interval(topology):
        return (
            action_context +
            "This contract describes an ongoing action. A clean interval entirely inside the target action is complete "
            "without showing approach, a predetermined destination, stopping, or return to start. Report the visible "
            "target-action phases with exact evidenceFrameIds from the supplied candidate frame inventory, but do not "
            "reject merely because the clip begins and ends while the action continues. These are sampled observations, "
            "not phase start/end timestamps. "
        )
    phase_requirements = [
        {"id": str(phase["id"]), "description": str(phase["label"])}
        for phase in topology["phases"]
    ]
    phase_ids = [phase["id"] for phase in phase_requirements]
    phase_requirements_text = json.dumps(phase_requirements, ensure_ascii=False)
    if not bool(topology.get("endpointEvidenceRequired", True)):
        return_instruction = (
            "The completion mode requires a visible return to the starting state. "
            if contract_completion_mode(contract) == "return_to_start"
            else "Do not add a return-to-start phase unless the completion mode explicitly requires one. "
        )
        return (
            action_context +
            "The target contract does not define required start or end postures. Judge completion from the listed "
            "visible action phases and the target's explicit completion mode. Do not infer a floor start, hang, or "
            "other unspecified endpoint posture. "
            + return_instruction
            + "Return one "
            "phaseEvidence entry per listed phase with its exact ID, visible true only when the frames support it, "
            "exact evidenceFrameIds copied from the supplied candidate frame "
            "inventory, and a short observable fact. If no exact candidate frame ID establishes a phase, return an "
            "empty evidenceFrameIds list. Missing or ambiguous required phase evidence leaves the review unresolved. "
            f"Required phase IDs and trusted descriptions in order: {phase_requirements_text}. "
            "These are sampled observations, not phase start/end timestamps. "
        )
    if not bool(topology.get("phaseEvidenceHardGate", True)):
        return (
            action_context +
            "The listed action phases are generated proposals, not trusted physical facts. Return one phaseEvidence "
            "entry per listed phase with its exact ID, visible true only when the frames support it, exact "
            "evidenceFrameIds copied from the supplied candidate frame inventory, and a short observable fact. "
            "If no exact candidate frame ID establishes the phase, return an empty evidenceFrameIds list. If any proposed phase is missing, ambiguous, or "
            "unsupported, do not approve; mark the review unclear so the interval stays unresolved. Do not turn an "
            "unsupported generated phase into a definitive rejection. Endpoint posture is not required by an "
            "action-only contract. "
        )
    return (
        action_context +
        "Report startStateMatch and endStateMatch as exactly match, mismatch, or uncertain; these generated posture expectations are advisory. "
        "Report phaseEvidence as one item for every listed phase, using only its exact ID. Set visible true only when "
        "the phase is actually shown; otherwise set visible false. Also cite exact evidenceFrameIds from the supplied "
        "candidate frame inventory for each visible phase; return [] when no exact tile establishes it. These IDs "
        "are sampled observations only, not phase start/end timestamps. "
        f"For approval, every phase must be visible exactly once in this exact order: {phase_requirements_text}. "
        "Do not copy the expected phase IDs unless the visible frames actually show each phase in the listed chronological order. "
        "A return-to-start candidate that begins at an interior/end-range state and returns to that same wrong state must report boundary mismatches even when its endpoints resemble each other. "
    )


def source_cut_candidate_evidence_inventory(candidate: SourceCutCandidate) -> list[dict[str, Any]]:
    """Return hash-verified frame IDs for one candidate, or no timing authority."""
    if not candidate.frame_paths:
        return []
    try:
        from .source_evidence import evidence_inventory

        return evidence_inventory({candidate.candidate_id: candidate.frame_paths})
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return []


def source_cut_candidate_timing_prompt(candidate: SourceCutCandidate) -> str:
    inventory = source_cut_candidate_evidence_inventory(candidate)
    if not inventory:
        return (
            f"Candidate {candidate.candidate_id} has no hash-validated tile inventory; "
            "leave evidenceFrameIds empty and timing unresolved. "
        )
    tiles = [
        {"id": frame["id"], "tileNumber": frame["tileNumber"],
         "sheet": frame["image"], "timestampSeconds": frame["timestampSeconds"]}
        for frame in inventory
    ]
    return (
        f"Candidate {candidate.candidate_id} exact evidence-frame IDs (sheet order within this candidate; match printed tile numbers): "
        f"{json.dumps(tiles, separators=(',', ':'))}. Cite only these IDs; do not return or infer timestamps. "
    )


def source_cut_equipment_timing_evidence(
    observations: Any,
    expected_ids: list[str],
    frame_inventory: list[dict[str, Any]],
    *,
    equipment_engaged: bool,
    source_time_offset_seconds: float = 0.0,
) -> dict[str, Any]:
    if not expected_ids:
        return {"status": "not_required", "roles": {}}
    if not equipment_engaged:
        return {
            "status": "unresolved",
            "reason": "equipment_not_confirmed_engaged",
            "roles": {},
        }
    from .source_evidence import temporal_observation_bins

    timing = temporal_observation_bins(
        observations,
        expected_ids,
        frame_inventory,
        id_field="requirementId",
        source_time_offset_seconds=source_time_offset_seconds,
        ordered=False,
    )
    return {"status": timing["status"], **timing}


def source_cut_pose_phase_prompt_context(candidate: SourceCutCandidate) -> str:
    coverage = candidate.motion_coverage if isinstance(candidate.motion_coverage, dict) else {}
    phase = coverage.get("candidateFullRepetitionPhaseCompletenessMetrics")
    if not isinstance(phase, dict):
        return ""
    state = source_window_completeness_state(
        {"candidateFullRepetitionPhaseCompletenessMetrics": phase}
    )
    signal = phase.get("phaseSignalEvidence")
    signal = signal if isinstance(signal, dict) else {}
    fields = {
        "status": state,
        "reason": phase.get("reason"),
        "majorPhaseSequence": phase.get("majorPhaseSequence"),
        "completeMajorCycle": phase.get("hasCompleteMajorCycle"),
        "singleMajorCycle": phase.get("hasSingleMajorCycle"),
        "returnPhase": phase.get("hasReturnPhase"),
        "dominantJoint": phase.get("dominantJoint"),
        "phaseSignalResolved": signal.get("resolved"),
    }
    compact = {key: value for key, value in fields.items() if value is not None}
    return (
        "Advisory pose-track phase estimate for this window (may be noisy): "
        f"{json.dumps(compact, separators=(',', ':'))}. Use it to cross-check possible "
        "boundary cuts; do not approve or reject from this estimate alone. Judge the "
        "visible frames for exercise identity, required phases, and clean boundaries. "
    )


def build_source_cut_candidate_choice_prompt(
    *,
    exercise_name: str,
    candidate_title: str,
    candidate: SourceCutCandidate,
    exercise_motion_contract: dict[str, Any] | None = None,
    source_reference_context: dict[str, Any] | None = None,
) -> str:
    if source_reference_context is not None:
        from .source_evidence import source_reference_visual_review_contract
        exercise_motion_contract = source_reference_visual_review_contract(
            exercise_motion_contract or {}, source_reference_context,
        )
        exercise_name = str(exercise_motion_contract.get('exerciseName') or exercise_name)
    candidate_lines = cut_candidate_attachment_prompt_lines([candidate])
    equipment_role_requirements = two_scale_equipment_role_requirements(
        exercise_name, exercise_motion_contract
    )
    equipment_role_policy = two_scale_equipment_role_policy(
        exercise_name, exercise_motion_contract
    )
    equipment_section = (
        "Required equipment role policy:\n"
        + equipment_role_policy
        + "\nSet namedEquipmentEngagedStatus to engaged only when every listed role condition is visibly established; "
        "use absent only when a required condition is visibly false, and unclear when any required role is not verifiable. "
        if equipment_role_requirements
        else "Set namedEquipmentEngagedStatus to not_applicable because the target has no named equipment requirement. "
    )
    topology = movement_topology_from_contract(exercise_motion_contract)
    completion_mode = contract_completion_mode(exercise_motion_contract)
    if completion_mode in {
        "return_to_start", "distinct_end_state", "active_travel", "stable_hold",
        "representative_cycle", "alternating_pair",
    }:
        cyclic_source = completion_mode == "return_to_start"
    else:
        cyclic_source = observable_motion_spec_requires_return(exercise_motion_contract)
    equipment_frame_requirements = two_scale_equipment_role_requirements(
        exercise_name, exercise_motion_contract
    )
    action_phase_schema = (
        (
            ',"startStateMatch":"match|mismatch|uncertain"'
            if bool(topology.get("endpointEvidenceRequired", True)) else ""
        )
        + ',"phaseEvidence":[{"phaseId":"exact id","visible":false,'
        '"evidence":"short visible fact","evidenceFrameIds":["candidateId:tileNumber"]}]'
        + (
            ',"endStateMatch":"match|mismatch|uncertain"'
            if bool(topology.get("endpointEvidenceRequired", True)) else ""
        )
        if topology is not None else ""
    )
    equipment_evidence_schema = (
        ',"equipmentEvidence":[{"requirementId":"equipment_1",'
        '"evidenceFrameIds":["candidateId:tileNumber"]}]'
        if equipment_frame_requirements else ""
    )
    equipment_timing_instruction = (
        "For timing only, return one equipmentEvidence row per listed equipment role in its supplied order, using IDs "
        + json.dumps([f"equipment_{index + 1}" for index in range(len(equipment_frame_requirements))])
        + ". Cite only tiles where that role's engagement is directly visible; use [] if unclear. Do not infer equipment use from body pose or another role. This evidence does not replace namedEquipmentEngagedStatus. "
        if equipment_frame_requirements else ""
    )
    unresolved_action_definition = (
        isinstance(exercise_motion_contract, dict)
        and exercise_motion_action_definition_review_reason(exercise_motion_contract) is not None
    )
    execution_rules = (
        "This is a cyclic reconstruction source context, not the final animation loop. "
        "Approve only when at least one complete repetition is visibly contained in the window, including both "
        "directions and a return, and all remaining frames continue the same exercise without setup or unrelated action. "
        "Continuous partial repetitions at the edges and additional full repetitions are allowed. "
        "A top-to-bottom-to-top or bottom-to-top-to-bottom cycle is complete. "
        "Audit the phase order within that repetition. Never infer an unseen turning point or return. "
        "Ordinary turnaround and continuation between repetitions are exercise motion, not setup or reset. "
        "Reject partial_movement when no complete repetition is visible; reject actual waiting, repositioning, "
        "equipment transitions, changed grip/support relationships, wrong action, unreadable or synthetic footage. "
    ) if cyclic_source else (
        "Determine completion from the target exercise and visible action. Apply the matching case below, not all cases. "
        "For a static hold, a sustained, visibly correct exercise posture is a complete useful interval. "
        "Do not require movement, a phase transition, entry into the posture, release, or a return; maintaining the target hold is exercise execution, not waiting or setup. "
        "For continuous travel or an ongoing activity, a representative interval of that activity is complete without approach, stopping, a destination, or an invented return. "
        "For a representative-cycle contract, judge the visible representative action interval; do not require return to an exact starting posture. "
        "For a distinct-end-state execution, require the defining action path to reach its distinct finish; do not require a return to start or infer an unspecified start posture. "
        "For an alternating-pair action, require the listed alternating action phases in order; do not add an unlisted return phase. "
        "For another discrete execution, require its meaningful start, full exercise-defining action path, and natural finish. "
        "Do not infer a missing phase, or reject a legitimate boundary merely because it is a bottom, contracted, lockout, or end-range posture. "
        "In every case, the whole interval must show the requested exercise with readable real footage, correct explicit qualifiers, and no material setup, reset, unrelated waiting, equipment transitions, or changed grip/support relationships. "
        "Reject still footage when the target requires motion, but do not classify a requested static hold as partial_movement merely because it is static. "
    )
    boundary_rules = (
        "completeMovement means at least one full repetition is visible inside the source context. "
        "startBoundaryClean and finishBoundaryClean mean the edge frames belong to uninterrupted exercise motion; "
        "they may be mid-repetition when a complete repetition is also present. "
        "Set either boundary field false for actual setup, waiting, equipment changes or unrelated movement at that edge. "
    ) if cyclic_source else (
        "completeMovement means the matching completion case above is visibly satisfied. "
        "For a static hold or ongoing activity, startBoundaryClean and finishBoundaryClean are true when both edges remain within the correct exercise action; starting or ending mid-hold or mid-travel is not a bad boundary. "
        "For a distinct-end-state action, the boundaries must not cut off the defining action or its distinct finish; no return to start is required. "
        "For an alternating-pair action, both listed phases must be visible in order without requiring an extra return phase. "
        "For another discrete action, the boundaries must not cut off its meaningful start, required phases, or natural finish. "
        "For every case, set the relevant boundary false for actual setup, unrelated waiting, cleanup, equipment transitions, or changed support/grip relationships at that edge. "
    )
    mapped_source_identity = isinstance(source_reference_context, dict)
    exercise_identity_label = "Source exercise" if mapped_source_identity else "Target exercise"
    identity_instruction = (
        "The approved source exercise identity and its authenticated action/variants define visible-motion identity; "
        "the target identity is retained for export and does not add a visible-load requirement. "
        if mapped_source_identity
        else "The target name supplies the requested exercise and its explicit qualifiers. "
    )
    identity_evidence_instruction = (
        "based on visible actions and the authenticated source variants"
        if mapped_source_identity
        else "based on visible actions and explicit target qualifiers"
    )
    visible_qualifier_instruction = (
        "Every visible exercise-changing qualifier in the supplied primary exercise identity must be satisfied by the frames, not inferred from the title. "
        if mapped_source_identity
        else "Every visible exercise-changing qualifier in the target name must be satisfied by the frames, not inferred from the title. "
    )
    prompt = (
        "Classify one candidate source-video cut for an exercise animation.\n"
        + identity_instruction + "No generated posture description is authoritative. "
        "Assess identity separately from trimming: identityMatch must be match, mismatch, or uncertain, "
        + identity_evidence_instruction + ". "
        "A partial cut of the right exercise is a boundary failure, not wrong_exercise. "
        "Give identityEvidence for every identity decision, including approval; give boundaryEvidence for a partial/bad-boundary/setup rejection. "
        "For an approved candidate, boundaryEvidence must be an empty string; do not describe positive boundary proof or expected endpoint posture. "
        "and qualityEvidence for mechanics, visibility, or synthetic-footage rejection. Describe visible observations, not an expected pose invented for the exercise. "
        "If the necessary evidence is unclear, use unclear or low_confidence instead of asserting a definite defect. "
        "For a static hold or continuous travel exercise, a stable representative interval is complete without approach, exit, or an invented return phase. "
        f"{exercise_identity_label}: {exercise_name}.\n"
        "Use only the attached source-window frames as evidence. Ignore title, labels, captions, and outside context.\n"
        + source_cut_pose_phase_prompt_context(candidate)
        + source_cut_candidate_timing_prompt(candidate)
        + "The candidate may have one or more chronological contact sheets. Read all sheets together in attachment order. "
        "Boundary audit sheets repeat the first or last frames at larger size; use them only to inspect whether the visible cut starts and ends cleanly. "
        f"{CONTACT_SHEET_READING_INSTRUCTIONS}"
        "Attachments are in this exact order:\n"
        + "\n".join(candidate_lines)
        + "\n\nClassify only this candidate. "
        "Ignore written labels, captions, arrows, diagrams, and instruction text; the visible body must perform all named actions/phases of the target movement. "
        f"{SOURCE_OVERLAY_VISIBILITY_INSTRUCTIONS}"
        + visible_qualifier_instruction
        + "Examples of qualifiers include load/weighted, equipment, support surface, stance, limb count, grip, body orientation, incline/decline, assisted/unsupported, and direction. "
        + (
            "If a qualifier such as weighted/load/equipment/support cannot be visually verified, reject as wrong_variant or unclear. "
            "When the target says weighted or loaded, a real external load/resistance must be visible as held, worn, attached, or connected to the moving person. "
            "Do not count bodyweight alone, a bench, floor, anchor strap, support belt, partner, or setup fixture as weighted unless an actual load or resistance is visibly attached or held. "
            if not (isinstance(source_reference_context, dict)
                    and source_reference_context.get("schemaVersion") == 1
                    and source_reference_context.get("allowedDifference") == "external_load_not_shown")
            else ""
        )
        + f"{equipment_section}"
        + equipment_timing_instruction
        + movement_topology_evidence_prompt(
            exercise_motion_contract, source_reference_context=source_reference_context,
        )
        + (
            "The target action definition is unresolved. Do not approve this interval based on a generic completion judgment; "
            "return uncertain/unclear so the existing source-review route can resolve the action definition. "
            if unresolved_action_definition else ""
        )
        + "When the target requires multiple action phases, showing only one is partial_movement; do not invent extra phases for a hold or require an extra repetition after the normal finish. "
        "Use the candidate id exactly as shown in the attachment list, for example A, B, or C; do not write 'Candidate A'. "
        "The code owns timing and will choose among separately reviewed candidates after classification; do not select a winner and do not return timestamps. "
        + execution_rules
        + "If unsure, set approved false and use unclear or low_confidence. "
        + "Keep identityEvidence, boundaryEvidence, qualityEvidence, and each phase evidence to one concise factual sentence of at most 12 words. "
        "Do not invent frame numbers, timestamps, selected candidate IDs, or chain-of-thought. "
        "reject must use only these fixed tags: wrong_exercise, wrong_variant, partial_movement, mechanics_inconsistent, contact_changed, bad_boundary, setup_or_filler, low_source_quality, low_confidence, synthetic_subject, unclear. Use [] only when approved is true. "
        + boundary_rules
        + "setupOrFiller must be true when material setup, unrelated waiting, adjustment, unrack/rerack, reset, or filler is inside the cut. Maintaining a requested static hold is not filler. "
        "Decision order: first set completeMovement, startBoundaryClean, finishBoundaryClean, and setupOrFiller from the visible frames; then set approved true only when completeMovement is true, both boundary fields are true, setupOrFiller is false, confidence is high, and reject is empty. "
        "If approved is false, reject must contain at least one matching tag. If approved is true, reject must be []. "
        "note must be one short sentence with at most 10 words.\n"
        "Return JSON only with exactly one row in this schema: {\"candidates\": [{\"id\": string, \"approved\": boolean, \"confidence\": number_0_to_1, \"completeMovement\": boolean, \"startBoundaryClean\": boolean, \"finishBoundaryClean\": boolean, \"setupOrFiller\": boolean, \"namedEquipmentEngagedStatus\": \"engaged|absent|unclear|not_applicable\", \"reject\": [string], \"note\": string, \"identityMatch\": \"match|mismatch|uncertain\", \"identityEvidence\": string, \"boundaryEvidence\": string, \"qualityEvidence\": string"
        + action_phase_schema
        + equipment_evidence_schema
        + "}]}. "
        "Classify from visible evidence only; code applies thresholds, retries, and failure handling."
    )
    if source_reference_context is not None:
        from .source_evidence import source_reference_review_prompt_section
        prompt += source_reference_review_prompt_section(source_reference_context)
    return prompt


def normalize_source_cut_candidate_id(value: object) -> str:
    text = str(value or "").strip().upper()
    if text.startswith("CANDIDATE "):
        text = text[len("CANDIDATE ") :].strip()
    return re.sub(r"[^A-Z0-9_-]", "", text)


def source_cut_frame_motion_rejection_reasons_from_visual_integrity(
    metrics: dict[str, Any],
    *,
    motion_coverage: dict[str, Any] | None = None,
) -> list[str]:
    if not metrics or not bool(metrics.get("passed", True)):
        return []
    diff_count = parse_optional_int(metrics.get("previousFrameDiffCount"))
    if diff_count is None or diff_count < 5:
        return []
    max_diff = parse_optional_float(metrics.get("maxPreviousFrameDiff")) or 0.0
    p90_diff = parse_optional_float(metrics.get("p90PreviousFrameDiff")) or 0.0
    active_ratio = parse_optional_float(metrics.get("activePreviousFrameDiffRatio")) or 0.0
    target_motion = (
        motion_coverage.get("targetMotionObservability")
        if isinstance(motion_coverage, dict)
        else None
    )
    active_travel_locomotion = (
        motion_coverage.get("activeTravelLocomotion")
        if isinstance(motion_coverage, dict)
        else None
    )
    active_travel_locomotion_passed = not (
        isinstance(active_travel_locomotion, dict)
        and bool(active_travel_locomotion.get("required"))
        and not bool(active_travel_locomotion.get("passed"))
    )
    if (
        isinstance(target_motion, dict)
        and bool(target_motion.get("required"))
        and bool(target_motion.get("passed"))
        and active_travel_locomotion_passed
    ):
        return []
    if max_diff < SOURCE_CUT_MIN_STATIC_MAX_FRAME_DIFF and p90_diff < SOURCE_CUT_MIN_P90_FRAME_DIFF:
        return ["source_cut_too_static"]
    if (
        active_ratio < SOURCE_CUT_MIN_ACTIVE_FRAME_DIFF_RATIO
        and p90_diff < SOURCE_CUT_MIN_P90_FRAME_DIFF
        and max_diff < SOURCE_CUT_WEAK_MOTION_MAX_FRAME_DIFF
    ):
        return ["source_cut_weak_visual_motion"]
    return []


def source_cut_candidates_payload(candidates: list[SourceCutCandidate]) -> list[dict[str, Any]]:
    return [
        {
            "candidateId": candidate.candidate_id,
            "startSeconds": candidate.window.start_seconds,
            "endSeconds": candidate.window.end_seconds,
            "framePaths": [str(path) for path in candidate.frame_paths],
            "boundaryAuditFramePaths": [str(path) for path in candidate.boundary_audit_frame_paths],
            "sampleFramePaths": [str(path) for path in candidate.sample_frame_paths],
            "visualIntegrity": candidate.visual_integrity,
            "frameMotionRejectionReasons": source_cut_frame_motion_rejection_reasons_from_visual_integrity(
                candidate.visual_integrity,
                motion_coverage=candidate.motion_coverage,
            ),
            "posePrefilter": candidate.pose_prefilter,
            **({"motionCoverage": candidate.motion_coverage} if candidate.motion_coverage else {}),
            **({"chunking": candidate.chunking} if candidate.chunking else {}),
            **({
                key: candidate.chunking[key]
                for key in ("exactBoundaryExpansionDepth", "exactBoundaryExpansionParentId")
                if key in candidate.chunking
            }),
        }
        for candidate in candidates
    ]


def source_cut_visual_integrity_is_pose_recovered(
    *,
    visual_integrity: Any,
    pose_prefilter: Any,
    motion_coverage: Any,
) -> bool:
    if not isinstance(visual_integrity, dict):
        return False
    if bool(visual_integrity.get("passed")):
        return True
    rejection_reasons = {
        str(reason)
        for reason in visual_integrity.get("rejectionReasons") or []
        if str(reason)
    }
    if rejection_reasons != {"source_cut_washed_out_or_fade_frame"}:
        return False
    target_motion = (
        motion_coverage.get("targetMotionObservability")
        if isinstance(motion_coverage, dict)
        else None
    )
    return bool(
        isinstance(pose_prefilter, dict)
        and pose_prefilter.get("enabled")
        and pose_prefilter.get("passed")
        and isinstance(target_motion, dict)
        and target_motion.get("required")
        and target_motion.get("passed")
    )


def source_window_completeness_state(metrics: dict[str, Any]) -> str:
    phase = metrics.get("candidateFullRepetitionPhaseCompletenessMetrics")
    if not isinstance(phase, dict):
        return "uncertain"
    if not bool(phase.get("required")):
        return "complete"
    if bool(phase.get("passed")):
        return "complete"
    reason = str(phase.get("reason") or "").lower()
    # A gap in the sampled pose evidence says the coarse scan could not observe
    # the phase, not that the phase is invalid; exact confirmation arbitrates.
    if ("unavailable" in reason or "insufficient" in reason
            or "missing_sample_coverage" in reason or "missing_exposure_pose_coverage" in reason):
        return "uncertain"
    if "one_way" in reason or "partial" in reason or bool(phase.get("finishAtExtreme")):
        return "partial"
    return "invalid"


SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITHOUT_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_EXERCISE_MATCH_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_FULL_MOVEMENT_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_START_VISIBLE_WITH_CONTRACT = 0.80
SOURCE_CUT_SCORECARD_MIN_FINISH_VISIBLE_WITH_CONTRACT = 0.80
SOURCE_CUT_SCORECARD_MIN_MECHANICS_CONSISTENCY_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_START_STATE_READY_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_START_BOUNDARY_CLEAN_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MIN_FINISH_BOUNDARY_CLEAN_WITH_CONTRACT = 0.85
SOURCE_CUT_SCORECARD_MAX_SETUP_OR_FILLER = 0.20
SOURCE_CUT_SCORECARD_MIN_SOURCE_QUALITY = 0.75
SOURCE_CUT_SCORECARD_MIN_CONFIDENCE = 0.75
SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY = 0.90
SOURCE_CUT_SCORECARD_REQUIRED_FIELDS = (
    "exercise_match",
    "full_movement",
    "start_visible",
    "finish_visible",
    "mechanics_consistency",
    "start_state_ready",
    "start_boundary_clean",
    "finish_boundary_clean",
    "setup_or_filler",
    "source_quality",
    "confidence",
)
SOURCE_CUT_SCORECARD_ALLOWED_REJECT_TAGS = frozenset(
    (
        "wrong_exercise",
        "wrong_variant",
        "partial_movement",
        "mechanics_inconsistent",
        "contact_changed",
        "bad_boundary",
        "setup_or_filler",
        "low_source_quality",
        "low_confidence",
        "synthetic_subject",
        "unclear",
        "invalid_reject_tag",
    )
)
SOURCE_CUT_SCORECARD_REJECT_TAG_ALIASES = {
    "none": "",
    "boundary_bad": "bad_boundary",
    "bad_start_boundary": "bad_boundary",
    "unclean_start_boundary": "bad_boundary",
    "start_boundary_unclean": "bad_boundary",
    "start_not_clean": "bad_boundary",
    "bad_finish_boundary": "bad_boundary",
    "unclean_finish_boundary": "bad_boundary",
    "finish_boundary_unclean": "bad_boundary",
    "finish_not_clean": "bad_boundary",
    "mostly_setup": "setup_or_filler",
    "mostly_setup_or_reset": "setup_or_filler",
    "setup_or_reset": "setup_or_filler",
    "setup_or_talking": "setup_or_filler",
    "slow_instruction": "setup_or_filler",
    "wrong_variation": "wrong_variant",
    "variant_mismatch": "wrong_variant",
    "mechanics_mismatch": "mechanics_inconsistent",
    "mechanics_changed": "mechanics_inconsistent",
    "inconsistent_mechanics": "mechanics_inconsistent",
    "grip_changed": "contact_changed",
    "support_changed": "contact_changed",
    "implement_changed": "contact_changed",
    "contact_or_support_changed": "contact_changed",
    "support_or_contact_changed": "contact_changed",
    "start_not_ready": "bad_boundary",
    "start_setup_not_ready": "bad_boundary",
    "loaded_start_not_ready": "bad_boundary",
    "target_start_not_ready": "bad_boundary",
    "start_state_not_ready": "bad_boundary",
    "start_boundary_bad": "bad_boundary",
    "finish_boundary_bad": "bad_boundary",
    "start_not_visible": "bad_boundary",
    "finish_not_visible": "bad_boundary",
    "starts_mid_movement": "partial_movement",
    "starts_mid_motion": "partial_movement",
    "mid_movement_start": "partial_movement",
    "mid_motion_start": "partial_movement",
    "not_real_footage": "synthetic_subject",
    "animated_or_synthetic": "synthetic_subject",
    "animation_or_synthetic": "synthetic_subject",
    "synthetic": "synthetic_subject",
    "body_cropped": "low_source_quality",
    "cropped_body": "low_source_quality",
    "out_of_frame": "low_source_quality",
    "obstruction": "low_source_quality",
}
SOURCE_CUT_MIN_SELECTED_SCORE = 0.50


def extract_json_object_with_trailing_repair(raw: str) -> dict[str, Any] | None:
    try:
        payload = extract_json_object(raw)
    except Exception:
        payload = None
    if isinstance(payload, dict):
        return payload
    text = str(raw or "").strip()
    start = text.find("{")
    if start < 0:
        return None
    candidate = text[start:].strip()
    repaired_candidate = repair_incomplete_json_object(candidate)
    if repaired_candidate is None:
        return None
    repaired_variants = [
        repaired_candidate,
        re.sub(r",(\s*[}\]])", r"\1", repaired_candidate),
    ]
    decoder = json.JSONDecoder()
    for repaired_text in dedupe_text(repaired_variants):
        try:
            repaired, _end = decoder.raw_decode(repaired_text)
        except json.JSONDecodeError:
            continue
        if isinstance(repaired, dict):
            return repaired
    return None


def repair_incomplete_json_object(text: str) -> str | None:
    stack: list[str] = []
    in_string = False
    escape = False
    for char in text:
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            stack.append("}")
        elif char == "[":
            stack.append("]")
        elif char in ("}", "]"):
            if not stack or stack[-1] != char:
                return None
            stack.pop()
    repaired = text
    if in_string:
        if escape and repaired.endswith("\\"):
            repaired = repaired[:-1]
        repaired += '"'
    return repaired + "".join(reversed(stack))


def source_cut_candidate_duration(candidate: SourceCutCandidate) -> float:
    return max(0.0, candidate.window.end_seconds - candidate.window.start_seconds)


def source_cut_scorecard_thresholds(*, has_contract: bool) -> dict[str, float]:
    return {
        "confidence": (
            SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_CLASSIFIER_MIN_CONFIDENCE_WITHOUT_CONTRACT
        ),
    }


def legacy_source_cut_scorecard_thresholds(*, has_contract: bool) -> dict[str, float]:
    identity_min = (
        SOURCE_CUT_SCORECARD_MIN_EXERCISE_MATCH_WITH_CONTRACT
        if has_contract
        else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
    )
    return {
        "exercise_match": identity_min,
        "full_movement": (
            SOURCE_CUT_SCORECARD_MIN_FULL_MOVEMENT_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "start_visible": (
            SOURCE_CUT_SCORECARD_MIN_START_VISIBLE_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "finish_visible": (
            SOURCE_CUT_SCORECARD_MIN_FINISH_VISIBLE_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "mechanics_consistency": (
            SOURCE_CUT_SCORECARD_MIN_MECHANICS_CONSISTENCY_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "start_state_ready": (
            SOURCE_CUT_SCORECARD_MIN_START_STATE_READY_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "start_boundary_clean": (
            SOURCE_CUT_SCORECARD_MIN_START_BOUNDARY_CLEAN_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "finish_boundary_clean": (
            SOURCE_CUT_SCORECARD_MIN_FINISH_BOUNDARY_CLEAN_WITH_CONTRACT
            if has_contract
            else SOURCE_CUT_SCORECARD_NO_CONTRACT_MIN_IDENTITY
        ),
        "setup_or_filler": SOURCE_CUT_SCORECARD_MAX_SETUP_OR_FILLER,
        "source_quality": SOURCE_CUT_SCORECARD_MIN_SOURCE_QUALITY,
        "confidence": SOURCE_CUT_SCORECARD_MIN_CONFIDENCE,
    }


def parse_source_cut_scorecard_score(value: Any) -> float | None:
    score = parse_optional_float(value)
    if score is None or not math.isfinite(score) or not 0.0 <= score <= 1.0:
        return None
    return score


def source_cut_scorecard_payload_has_valid_confidence(payload: dict[str, Any]) -> bool:
    candidates = source_cut_scorecard_candidate_payloads(payload)
    classifier_candidates = [
        candidate
        for candidate in candidates
        if any(key in candidate for key in ("approved", "accepted", "valid", "pass"))
    ]
    return all(
        parse_source_cut_scorecard_score(candidate.get("confidence")) is not None
        for candidate in classifier_candidates
    )


def source_cut_scorecard_candidate_payloads(payload: dict[str, Any]) -> list[dict[str, Any]]:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return []
    return [item for item in candidates if isinstance(item, dict)]


def normalize_source_cut_scorecard_reject_tags(value: Any) -> tuple[list[str], list[str]]:
    raw_items: list[Any]
    if value is None:
        raw_items = []
    elif isinstance(value, str):
        raw_items = re.split(r"[,;\n]+", value)
    elif isinstance(value, Iterable) and not isinstance(value, (dict, bytes, bytearray)):
        raw_items = list(value)
    else:
        raw_items = [value]

    tags: list[str] = []
    invalid_tags: list[str] = []
    for item in raw_items:
        raw_tag = slugify(str(item or "")).replace("-", "_")
        tag = SOURCE_CUT_SCORECARD_REJECT_TAG_ALIASES.get(raw_tag, raw_tag)
        if not tag:
            continue
        if tag not in SOURCE_CUT_SCORECARD_ALLOWED_REJECT_TAGS:
            invalid_tags.append(raw_tag)
            tag = "invalid_reject_tag"
        if tag not in tags:
            tags.append(tag)
    return tags, invalid_tags


def source_cut_classifier_note_conflict_reasons(*, approved: bool | None, note: str) -> list[str]:
    if approved is not True or not note:
        return []
    lower_note = note.lower()
    lower_note = re.sub(
        r"\b(?:no|not|without|does not include|doesn't include|does not show|doesn't show)\s+"
        r"(?:material\s+)?(?:setup|reset|filler|cleanup|partial|wrong|missing|lacking)\b",
        " ",
        lower_note,
    )
    conflict_phrases = (
        "cannot verify",
        "can't verify",
        "not visible",
        "not clearly",
        "unclear",
        "setup",
        "reset",
        "partial",
        "wrong",
        "different variant",
        "different variation",
        "missing",
        "lacks",
    )
    if any(phrase in lower_note for phrase in conflict_phrases):
        return ["source_cut_classifier_note_conflict"]
    return []


def normalize_boundary_state_match(value: Any) -> str | None:
    normalized = slugify(str(value or "")).replace("-", "_")
    aliases = {
        "matches": "match",
        "matched": "match",
        "true": "match",
        "does_not_match": "mismatch",
        "not_match": "mismatch",
        "false": "mismatch",
        "unknown": "uncertain",
        "unclear": "uncertain",
    }
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in {"match", "mismatch", "uncertain"} else None


def topology_phase_evidence(
    value: Any,
) -> tuple[list[dict[str, Any]], list[str]]:
    if not isinstance(value, list):
        return [], ["phaseEvidence"]
    evidence: list[dict[str, Any]] = []
    missing_fields: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            missing_fields.append(f"phaseEvidence[{index}]")
            continue
        phase_id = str(item.get("phaseId") or item.get("phase_id") or "").strip()
        visible = parse_optional_bool(item.get("visible"))
        observation = str(item.get("evidence") or "").strip()
        if not phase_id:
            missing_fields.append(f"phaseEvidence[{index}].phaseId")
        if visible is None:
            missing_fields.append(f"phaseEvidence[{index}].visible")
        if visible is True and not observation:
            missing_fields.append(f"phaseEvidence[{index}].evidence")
        evidence.append({
            "phaseId": phase_id,
            "visible": visible,
            "evidence": observation,
            "evidenceFrameIds": (
                [str(frame_id) for frame_id in item.get("evidenceFrameIds", [])]
                if isinstance(item.get("evidenceFrameIds"), list)
                and all(isinstance(frame_id, str) for frame_id in item.get("evidenceFrameIds", []))
                else []
            ),
        })
    return evidence, missing_fields


def topology_evidence_rejection_reasons(
    payload: dict[str, Any],
    movement_topology: dict[str, Any],
    *,
    frame_inventory: list[dict[str, Any]] | None = None,
    source_time_offset_seconds: float = 0.0,
) -> tuple[dict[str, Any], list[str], list[str]]:
    start_match = normalize_boundary_state_match(payload.get("startStateMatch"))
    end_match = normalize_boundary_state_match(payload.get("endStateMatch"))
    evidence, evidence_missing_fields = topology_phase_evidence(payload.get("phaseEvidence"))
    missing_fields = list(evidence_missing_fields)
    ongoing_action_interval = movement_topology_accepts_ongoing_action_interval(movement_topology)
    phase_evidence_hard_gate = bool(movement_topology.get("phaseEvidenceHardGate", True))
    endpoint_evidence_required = bool(movement_topology.get("endpointEvidenceRequired", True))
    if start_match is None and endpoint_evidence_required:
        missing_fields.append("startStateMatch")
    if end_match is None and endpoint_evidence_required and not ongoing_action_interval:
        missing_fields.append("endStateMatch")
    blocking_missing_fields = [
        field
        for field in missing_fields
        if phase_evidence_hard_gate or not field.startswith("phaseEvidence")
    ]

    expected_phase_ids = [
        str(phase.get("id") or "").strip()
        for phase in movement_topology.get("phases", [])
        if isinstance(phase, dict)
    ]
    observed_phase_ids = [
        str(item.get("phaseId") or "") for item in evidence if item.get("visible") is True
    ]
    visible_evidence = [item for item in evidence if item.get("visible") is True]
    reasons: list[str] = []
    boundary_hard_gate = bool(movement_topology.get("boundaryStateHardGate", True))
    boundary_warnings = []
    if endpoint_evidence_required and start_match != "match":
        boundary_warnings.append("inferred_start_posture_mismatch_or_uncertain")
    if endpoint_evidence_required and not ongoing_action_interval and end_match != "match":
        boundary_warnings.append("inferred_end_posture_mismatch_or_uncertain")
    if endpoint_evidence_required and boundary_hard_gate and start_match != "match":
        reasons.append("source_cut_contract_start_state_mismatch" if start_match == "mismatch" else "source_cut_contract_start_state_uncertain")
    if endpoint_evidence_required and boundary_hard_gate and not ongoing_action_interval and end_match != "match":
        reasons.append("source_cut_contract_end_state_mismatch" if end_match == "mismatch" else "source_cut_contract_end_state_uncertain")
    phase_evidence_complete = (
        [str(item.get("phaseId") or "") for item in evidence] == expected_phase_ids
        and all(item.get("visible") is True and item.get("evidence") for item in evidence)
    )
    from .source_evidence import temporal_observation_bins

    phase_timing = temporal_observation_bins(
        evidence,
        expected_phase_ids,
        frame_inventory or [],
        id_field="phaseId",
        source_time_offset_seconds=source_time_offset_seconds,
        require_visible=True,
    )
    if phase_evidence_hard_gate and phase_timing.get("status") != "sampled":
        reasons.append("source_cut_contract_phase_timing_unresolved")
    if phase_evidence_hard_gate:
        if not phase_evidence_complete:
            reasons.append("source_cut_contract_phase_sequence_mismatch")
        for field in evidence_missing_fields:
            reasons.append(f"source_cut_scorecard_missing_{field}")
    elif not phase_evidence_complete:
        reasons.append("source_cut_scorecard_action_phase_evidence_unresolved")
    if endpoint_evidence_required and start_match is None:
        reasons.append("source_cut_scorecard_missing_startStateMatch")
    if endpoint_evidence_required and end_match is None and not ongoing_action_interval:
        reasons.append("source_cut_scorecard_missing_endStateMatch")
    return (
        {
            "required": True,
            "passed": not reasons,
            "reason": (
                "ongoing_action_interval_requires_start_state_and_action_phases"
                if ongoing_action_interval
                else "complete_movement_requires_boundary_states_and_action_phases"
            ),
            "completionMode": movement_topology.get("completionMode"),
            "expectedStartState": movement_topology.get("startState"),
            "expectedEndState": movement_topology.get("endState"),
            "expectedPhaseIds": expected_phase_ids,
            "phaseEvidenceHardGate": phase_evidence_hard_gate,
            "boundaryStateHardGate": boundary_hard_gate,
            "advisoryBoundaryWarnings": boundary_warnings,
            "startStateMatch": start_match,
            "endStateMatch": end_match,
            "phaseEvidence": evidence,
            "phaseTimingEvidence": phase_timing,
            "observedPhaseIds": observed_phase_ids,
            "endStateRequired": not ongoing_action_interval,
            "endpointEvidenceRequired": endpoint_evidence_required,
            "actionPhaseEvidenceComplete": phase_evidence_complete,
            "actionDefinitionTrusted": movement_topology.get("actionDefinitionTrusted") is True,
        },
        dedupe_text(reasons),
        dedupe_text(blocking_missing_fields),
    )


def source_cut_camera_stability_classification(
    candidate: SourceCutCandidate | None,
) -> str:
    if candidate is None:
        return "unknown"
    metrics = candidate.visual_integrity.get("backgroundCameraStability")
    if not isinstance(metrics, dict):
        return "unknown"
    return str(metrics.get("classification") or "unknown")


def apply_source_cut_camera_stability_score(
    score: float,
    *,
    candidate: SourceCutCandidate | None,
) -> float:
    if source_cut_camera_stability_classification(candidate) == "moderate":
        return max(0.0, score - 0.04)
    return score


def source_cut_scorecard_row(
    payload: dict[str, Any],
    *,
    candidates_by_id: dict[str, SourceCutCandidate],
    thresholds: dict[str, float],
    legacy_thresholds: dict[str, float],
    movement_topology: dict[str, Any] | None = None,
    required_equipment: str = "none",
    equipment_timing_requirement_ids: list[str] | None = None,
    source_time_offset_seconds: float = 0.0,
) -> dict[str, Any]:
    candidate_id = normalize_source_cut_candidate_id(
        payload.get("id")
        or payload.get("candidate_id")
        or payload.get("candidateId")
    )
    uses_classifier_schema = any(
        key in payload
        for key in ("approved", "accepted", "valid", "pass")
    )
    reject_tags, invalid_reject_tags = normalize_source_cut_scorecard_reject_tags(payload.get("reject"))
    note = str(payload.get("note") or payload.get("reason") or "").strip()
    if len(note) > 180:
        note = note[:180].rstrip() + "..."

    if uses_classifier_schema:
        approved_value = (
            payload.get("approved")
            if "approved" in payload
            else payload.get("accepted")
            if "accepted" in payload
            else payload.get("valid")
            if "valid" in payload
            else payload.get("pass")
        )
        approved = parse_optional_bool(approved_value)
        confidence = parse_source_cut_scorecard_score(payload.get("confidence"))
        missing_fields = []
        if approved is None:
            missing_fields.append("approved")
        if confidence is None:
            missing_fields.append("confidence")
        complete_movement = first_bool(
            payload.get("completeMovement"),
            payload.get("complete_movement"),
            payload.get("fullMovement"),
            payload.get("full_movement"),
        )
        start_boundary_clean = first_bool(
            payload.get("startBoundaryClean"),
            payload.get("start_boundary_clean"),
            payload.get("startClean"),
            payload.get("start_clean"),
        )
        finish_boundary_clean = first_bool(
            payload.get("finishBoundaryClean"),
            payload.get("finish_boundary_clean"),
            payload.get("finishClean"),
            payload.get("finish_clean"),
            payload.get("endBoundaryClean"),
            payload.get("end_boundary_clean"),
        )
        setup_or_filler = first_bool(
            payload.get("setupOrFiller"),
            payload.get("setup_or_filler"),
            payload.get("mostlySetup"),
            payload.get("mostly_setup"),
        )
        if complete_movement is None:
            missing_fields.append("completeMovement")
        if start_boundary_clean is None:
            missing_fields.append("startBoundaryClean")
        if finish_boundary_clean is None:
            missing_fields.append("finishBoundaryClean")
        if setup_or_filler is None:
            missing_fields.append("setupOrFiller")
        equipment_status = str(
            payload.get("namedEquipmentEngagedStatus")
            or payload.get("named_equipment_engaged_status")
            or ""
        ).strip().casefold()
        valid_equipment_statuses = {"engaged", "absent", "unclear", "not_applicable"}
        equipment_required = normalize_observed_equipment_name(required_equipment) != "none"
        if equipment_required and equipment_status not in valid_equipment_statuses:
            missing_fields.append("namedEquipmentEngagedStatus")

        candidate = candidates_by_id.get(candidate_id)
        frame_inventory = (
            source_cut_candidate_evidence_inventory(candidate)
            if candidate is not None
            else []
        )
        target_motion_observability = (
            candidate.motion_coverage.get("targetMotionObservability")
            if candidate is not None and isinstance(candidate.motion_coverage, dict)
            else None
        )
        ongoing_action_interval = movement_topology_accepts_ongoing_action_interval(movement_topology)
        allowed_ongoing_reject_tags = {"partial_movement"}
        if start_boundary_clean is True:
            allowed_ongoing_reject_tags.add("bad_boundary")
        ongoing_action_override = bool(
            ongoing_action_interval
            and candidate is not None
            and bool(candidate.motion_coverage.get("passed"))
            and isinstance(target_motion_observability, dict)
            and bool(target_motion_observability.get("passed"))
            and start_boundary_clean is not False
            and setup_or_filler is not True
            and not invalid_reject_tags
            and set(reject_tags).issubset(allowed_ongoing_reject_tags)
        )
        effective_approved = approved is True or ongoing_action_override

        rejection_reasons: list[str] = []
        if candidate_id not in candidates_by_id:
            rejection_reasons.append("source_cut_scorecard_unknown_candidate_id")
        for field in missing_fields:
            rejection_reasons.append(f"source_cut_scorecard_missing_{field}")
        if not effective_approved:
            rejection_reasons.append("source_cut_model_rejected")
            if not reject_tags:
                rejection_reasons.append("source_cut_scorecard_missing_reject_tag")
        if complete_movement is False and not ongoing_action_override:
            rejection_reasons.append("source_cut_partial_movement")
        if start_boundary_clean is False:
            rejection_reasons.append("source_cut_start_boundary_bad")
        if finish_boundary_clean is False and not ongoing_action_override:
            rejection_reasons.append("source_cut_finish_boundary_bad")
        if setup_or_filler is True:
            rejection_reasons.append("source_cut_setup_or_filler")
        if equipment_required and equipment_status == "absent":
            rejection_reasons.append("source_cut_required_equipment_absent")
        elif equipment_required and equipment_status in {"unclear", "not_applicable"}:
            rejection_reasons.append("source_cut_required_equipment_unverified")
        if invalid_reject_tags:
            rejection_reasons.append("source_cut_scorecard_invalid_reject_tag")
        for tag in reject_tags:
            if ongoing_action_override and tag in allowed_ongoing_reject_tags:
                continue
            rejection_reasons.append(f"source_cut_scorecard_reject_{tag}")
        if confidence is not None and confidence < thresholds["confidence"]:
            rejection_reasons.append("source_cut_low_confidence")
        rejection_reasons.extend(
            source_cut_classifier_note_conflict_reasons(
                approved=effective_approved,
                note=note,
            )
        )
        topology_evidence = None
        if movement_topology is not None:
            topology_evidence, topology_reasons, topology_missing_fields = topology_evidence_rejection_reasons(
                payload,
                movement_topology,
                frame_inventory=frame_inventory,
                source_time_offset_seconds=source_time_offset_seconds,
            )
            if isinstance(topology_evidence, dict):
                phase_timing = topology_evidence.get("phaseTimingEvidence")
                if isinstance(phase_timing, dict):
                    phase_timing["candidateId"] = candidate_id
                    if candidate is not None:
                        phase_timing["candidateWindowSourceSeconds"] = {
                            "start": float(candidate.window.start_seconds) + float(source_time_offset_seconds),
                            "end": float(candidate.window.end_seconds) + float(source_time_offset_seconds),
                        }
            rejection_reasons.extend(topology_reasons)
            missing_fields.extend(topology_missing_fields)
            if (
                isinstance(topology_evidence, dict)
                and topology_evidence.get("actionPhaseEvidenceComplete") is False
                and topology_evidence.get("actionDefinitionTrusted") is not True
            ):
                phase_only_reasons = {
                    "source_cut_model_rejected",
                    "source_cut_partial_movement",
                    "source_cut_scorecard_reject_partial_movement",
                    "source_cut_scorecard_action_phase_evidence_unresolved",
                    "source_cut_contract_phase_sequence_mismatch",
                                        "source_cut_contract_phase_order_invalid",
                }
                if set(rejection_reasons) <= phase_only_reasons:
                    rejection_reasons = ["source_cut_scorecard_action_phase_evidence_unresolved"]

        phase_metrics = (
            candidate.motion_coverage.get("candidateFullRepetitionPhaseCompletenessMetrics")
            if candidate is not None
            else None
        )
        phase_range_ratio = (
            parse_optional_float(phase_metrics.get("dominantMotionRangeRatio"))
            if isinstance(phase_metrics, dict)
            else None
        )
        minimum_phase_range_ratio = (
            parse_optional_float(phase_metrics.get("minDominantMotionRangeRatio"))
            if isinstance(phase_metrics, dict)
            else None
        )
        endpoint_phase_delta_ratio = (
            parse_optional_float(phase_metrics.get("endpointPhaseDeltaRatio"))
            if isinstance(phase_metrics, dict)
            else None
        )
        maximum_endpoint_delta_ratio = (
            parse_optional_float(phase_metrics.get("maxEndpointPhaseDeltaRatio"))
            if isinstance(phase_metrics, dict)
            else None
        )
        phase_signal_evidence = (
            phase_metrics.get("phaseSignalEvidence")
            if isinstance(phase_metrics, dict)
            else None
        )
        phase_resolved_from_clip_noise = bool(
            isinstance(phase_signal_evidence, dict)
            and phase_signal_evidence.get("resolved") is True
        )
        legacy_high_margin_phase_evidence = bool(
            phase_range_ratio is not None
            and minimum_phase_range_ratio is not None
            and phase_range_ratio >= minimum_phase_range_ratio * 2.0
            and endpoint_phase_delta_ratio is not None
            and maximum_endpoint_delta_ratio is not None
            and endpoint_phase_delta_ratio <= maximum_endpoint_delta_ratio * 0.4
        )
        # Deterministic pose coverage is evidence about technical observability,
        # not exercise identity.  Keep the diagnostic, but never let it erase a
        # semantic rejection such as wrong exercise, setup/filler, or partial
        # movement.
        deterministic_full_cycle_override = bool(
            candidate is not None
            and candidate.motion_coverage.get("passed") is True
            and isinstance(phase_metrics, dict)
            and phase_metrics.get("passed") is True
            and phase_metrics.get("hasCompleteMajorCycle") is True
            and (phase_resolved_from_clip_noise or legacy_high_margin_phase_evidence)
            and setup_or_filler is not True
            and finish_boundary_clean is not False
            and set(reject_tags).issubset({"bad_boundary"})
            and not (
                set(reject_tags)
                & {
                    "wrong_exercise",
                    "wrong_variant",
                    "mechanics_inconsistent",
                    "contact_changed",
                    "low_source_quality",
                    "synthetic_subject",
                    "unclear",
                }
            )
        )
        paired_completion = False
        if candidate is not None:
            from exercise_motion_pkg.source_evidence import paired_cycle_requirements, resolve_paired_cycle_semantics
            pair_context = candidate.motion_coverage.get('pairedActionReviewContext') or {}
            pair_proof = candidate.motion_coverage.get('pairedActionReview') or {}
            pair_contract = candidate.exercise_motion_contract
            pair_paths = [Path(path) for path in pair_context.get('imagePaths', [])]
            paired_completion = bool(
                pair_context.get('geometry', {}).get('memberPhaseChecksPassed') is True
                and len(pair_paths) == (6 if (pair_contract or {}).get("playbackMode") == "once" else 5)
                and all(path.is_file() for path in pair_paths)
                and [file_sha256(path) for path in pair_paths] == pair_context.get('imageSha256')
                and pair_proof.get('memberIntervals') == pair_context.get('memberIntervals')
                and pair_proof.get('sourceVideoSha256') == pair_context.get('sourceVideoSha256')
                and pair_proof.get('imageSha256') == pair_context.get('imageSha256')
                and resolve_paired_cycle_semantics(pair_proof.get('answer'),
                    paired_cycle_requirements(pair_contract))['passed']
                and str(payload.get('identityMatch') or '').casefold() == 'match'
                and setup_or_filler is False and start_boundary_clean is True and finish_boundary_clean is True
                and set(reject_tags) <= {'partial_movement', 'bad_boundary'}) if pair_proof else False
        deterministic_full_cycle_override = deterministic_full_cycle_override or paired_completion
        if deterministic_full_cycle_override:
            boundary_only_reasons = {
                "source_cut_model_rejected",
                "source_cut_partial_movement",
                "source_cut_start_boundary_bad",
                "source_cut_scorecard_reject_bad_boundary",
                "source_cut_contract_start_state_mismatch",
                "source_cut_contract_phase_sequence_mismatch",
                            }
            if paired_completion:
                # Completion of a selected pair belongs to its measured member
                # criterion, not the coarse single-cycle question. Identity,
                # equipment, setup, contact and quality objections remain intact.
                boundary_only_reasons.update({'source_cut_scorecard_reject_partial_movement',
                    'source_cut_contract_phase_timing_unresolved'})
                complete_movement = True
            rejection_reasons = [
                reason for reason in rejection_reasons if reason not in boundary_only_reasons
            ]
        equipment_timing = source_cut_equipment_timing_evidence(
            payload.get("equipmentEvidence"),
            equipment_timing_requirement_ids or [],
            frame_inventory,
            equipment_engaged=equipment_status == "engaged",
            source_time_offset_seconds=source_time_offset_seconds,
        )
        equipment_timing["candidateId"] = candidate_id
        if candidate is not None:
            equipment_timing["candidateWindowSourceSeconds"] = {
                "start": float(candidate.window.start_seconds) + float(source_time_offset_seconds),
                "end": float(candidate.window.end_seconds) + float(source_time_offset_seconds),
            }
        deduped_reasons = dedupe_text(rejection_reasons)
        model_score = apply_source_cut_camera_stability_score(
            0.0 if confidence is None else confidence,
            candidate=candidate,
        )
        return {
            "id": candidate_id,
            "approved": approved,
            "confidence": confidence,
            "completeMovement": complete_movement,
            "startBoundaryClean": start_boundary_clean,
            "finishBoundaryClean": finish_boundary_clean,
            "setupOrFiller": setup_or_filler,
            "namedEquipmentEngagedStatus": equipment_status or None,
            "requiredEquipment": required_equipment if equipment_required else "none",
            "reject": reject_tags,
            "invalidRejectTags": invalid_reject_tags,
            "note": note,
            "identityMatch": payload.get("identityMatch"),
            "identityEvidence": payload.get("identityEvidence"),
            "boundaryEvidence": payload.get("boundaryEvidence") if approved is not True else "",
            "qualityEvidence": payload.get("qualityEvidence"),
            "clefTypedDecisionSummary": payload.get("clefTypedDecisionSummary"),
            "score": clamp_unit(model_score),
            "passed": not deduped_reasons,
            "rejectionReasons": deduped_reasons,
            "missingFields": missing_fields,
            "movementTopologyEvidence": topology_evidence,
            "equipmentTimingEvidence": equipment_timing,
            "ongoingActionIntervalOverride": ongoing_action_override,
            "deterministicFullCycleOverride": deterministic_full_cycle_override,
            "pairedCompletionCriterion": paired_completion,
            "cameraStabilityClassification": source_cut_camera_stability_classification(candidate),
        }

    scores = {
        field: parse_source_cut_scorecard_score(payload.get(field))
        for field in SOURCE_CUT_SCORECARD_REQUIRED_FIELDS
    }
    missing_fields = [field for field, value in scores.items() if value is None]

    rejection_reasons: list[str] = []
    if candidate_id not in candidates_by_id:
        rejection_reasons.append("source_cut_scorecard_unknown_candidate_id")
    for field in missing_fields:
        rejection_reasons.append(f"source_cut_scorecard_missing_{field}")
    if invalid_reject_tags:
        rejection_reasons.append("source_cut_scorecard_invalid_reject_tag")
    for tag in reject_tags:
        rejection_reasons.append(f"source_cut_scorecard_reject_{tag}")

    exercise_match = scores["exercise_match"]
    full_movement = scores["full_movement"]
    start_visible = scores["start_visible"]
    finish_visible = scores["finish_visible"]
    mechanics_consistency = scores["mechanics_consistency"]
    start_state_ready = scores["start_state_ready"]
    start_boundary_clean = scores["start_boundary_clean"]
    finish_boundary_clean = scores["finish_boundary_clean"]
    setup_or_filler = scores["setup_or_filler"]
    source_quality = scores["source_quality"]
    confidence = scores["confidence"]
    if exercise_match is not None and exercise_match < legacy_thresholds["exercise_match"]:
        rejection_reasons.append("source_cut_wrong_exercise")
    if full_movement is not None and full_movement < legacy_thresholds["full_movement"]:
        rejection_reasons.append("source_cut_partial_movement")
    if start_visible is not None and start_visible < legacy_thresholds["start_visible"]:
        rejection_reasons.append("source_cut_start_not_visible")
    if finish_visible is not None and finish_visible < legacy_thresholds["finish_visible"]:
        rejection_reasons.append("source_cut_finish_not_visible")
    if mechanics_consistency is not None and mechanics_consistency < legacy_thresholds["mechanics_consistency"]:
        rejection_reasons.append("source_cut_mechanics_inconsistent")
    if start_state_ready is not None and start_state_ready < legacy_thresholds["start_state_ready"]:
        rejection_reasons.append("source_cut_scorecard_reject_start_state_not_ready")
        rejection_reasons.append("source_cut_start_state_not_ready")
    if start_boundary_clean is not None and start_boundary_clean < legacy_thresholds["start_boundary_clean"]:
        rejection_reasons.append("source_cut_scorecard_reject_start_boundary_bad")
        rejection_reasons.append("source_cut_start_boundary_bad")
    if finish_boundary_clean is not None and finish_boundary_clean < legacy_thresholds["finish_boundary_clean"]:
        rejection_reasons.append("source_cut_scorecard_reject_finish_boundary_bad")
        rejection_reasons.append("source_cut_finish_boundary_bad")
    if setup_or_filler is not None and setup_or_filler > legacy_thresholds["setup_or_filler"]:
        rejection_reasons.append("source_cut_setup_or_filler")
    if source_quality is not None and source_quality < legacy_thresholds["source_quality"]:
        rejection_reasons.append("source_cut_low_source_quality")
    if confidence is not None and confidence < legacy_thresholds["confidence"]:
        rejection_reasons.append("source_cut_low_confidence")

    deduped_reasons: list[str] = []
    for reason in rejection_reasons:
        if reason not in deduped_reasons:
            deduped_reasons.append(reason)

    score_values = [
        exercise_match,
        full_movement,
        start_visible,
        finish_visible,
        mechanics_consistency,
        start_state_ready,
        start_boundary_clean,
        finish_boundary_clean,
        None if setup_or_filler is None else 1.0 - setup_or_filler,
        source_quality,
        confidence,
    ]
    resolved_score_values = [float(value) for value in score_values if value is not None]
    candidate = candidates_by_id.get(candidate_id)
    model_score = apply_source_cut_camera_stability_score(
        min(resolved_score_values) if len(resolved_score_values) == len(score_values) else 0.0,
        candidate=candidate,
    )
    return {
        "id": candidate_id,
        "exercise_match": exercise_match,
        "full_movement": full_movement,
        "start_visible": start_visible,
        "finish_visible": finish_visible,
        "mechanics_consistency": mechanics_consistency,
        "start_state_ready": start_state_ready,
        "start_boundary_clean": start_boundary_clean,
        "finish_boundary_clean": finish_boundary_clean,
        "setup_or_filler": setup_or_filler,
        "source_quality": source_quality,
        "confidence": confidence,
        "reject": reject_tags,
        "invalidRejectTags": invalid_reject_tags,
        "note": note,
        "clefTypedDecisionSummary": payload.get("clefTypedDecisionSummary"),
        "score": clamp_unit(model_score),
        "passed": not deduped_reasons,
        "rejectionReasons": deduped_reasons,
        "missingFields": missing_fields,
        "cameraStabilityClassification": source_cut_camera_stability_classification(candidate),
    }


def _cut_scorecard_quality(row: dict[str, Any]) -> tuple[float | None, float | None]:
    """Return comparable movement-completeness and endpoint-evidence scores."""
    def value(*keys: str) -> float | None:
        for key in keys:
            if key not in row or row[key] is None:
                continue
            raw = row[key]
            if isinstance(raw, bool):
                return float(raw)
            parsed = parse_optional_float(raw)
            if parsed is not None:
                return clamp_unit(parsed)
        return None

    completeness = value("completeMovement", "full_movement", "fullMovement")
    endpoint_values = {
        "start": value("startBoundaryClean", "start_boundary_clean"),
        "end": value("finishBoundaryClean", "finish_boundary_clean"),
    }
    topology = row.get("movementTopologyEvidence")
    if isinstance(topology, dict):
        state_scores = {
            "match": 1.0,
            "uncertain": 0.5,
            "mismatch": 0.0,
        }
        for endpoint, key in (("start", "startStateMatch"), ("end", "endStateMatch")):
            state = topology.get(key)
            if endpoint_values[endpoint] is None and isinstance(state, str) and state.casefold() in state_scores:
                endpoint_values[endpoint] = state_scores[state.casefold()]
    endpoint_quality = (
        sum(endpoint_values.values()) / 2.0
        if all(score is not None for score in endpoint_values.values())
        else None
    )
    return completeness, endpoint_quality


def build_source_cut_scorecard_ranking(
    payload: dict[str, Any],
    candidates: list[SourceCutCandidate],
    *,
    has_contract: bool,
    raw: str,
    movement_topology: dict[str, Any] | None = None,
    required_equipment: str = "none",
    equipment_timing_requirement_ids: list[str] | None = None,
    source_time_offset_seconds: float = 0.0,
) -> LoopRanking:
    thresholds = source_cut_scorecard_thresholds(has_contract=has_contract)
    legacy_thresholds = legacy_source_cut_scorecard_thresholds(has_contract=has_contract)
    candidates_by_id = {
        normalize_source_cut_candidate_id(candidate.candidate_id): candidate
        for candidate in candidates
    }
    rows = [
        source_cut_scorecard_row(
            item,
            candidates_by_id=candidates_by_id,
            thresholds=thresholds,
            legacy_thresholds=legacy_thresholds,
            movement_topology=movement_topology,
            required_equipment=required_equipment,
            equipment_timing_requirement_ids=equipment_timing_requirement_ids,
            source_time_offset_seconds=source_time_offset_seconds,
        )
        for item in source_cut_scorecard_candidate_payloads(payload)
    ]
    passing: list[tuple[SourceCutCandidate, dict[str, Any]]] = []
    for row in rows:
        candidate = candidates_by_id.get(str(row["id"]))
        phase_metrics = candidate.motion_coverage.get("candidateFullRepetitionPhaseCompletenessMetrics") if candidate else None
        if isinstance(phase_metrics, dict) and phase_metrics_have_resolved_partial_cycle(phase_metrics):
            row["passed"] = False
            row["rejectionReasons"] = dedupe_text([*row["rejectionReasons"], "source_cut_pose_confirmed_partial_movement"])
        if candidate is None or not bool(row["passed"]):
            continue
        passing.append((candidate, row))

    quality = [_cut_scorecard_quality(row) for _, row in passing]
    rank_completeness = bool(quality) and all(item[0] is not None for item in quality)
    rank_endpoints = bool(quality) and all(item[1] is not None for item in quality)

    base_payload: dict[str, Any] = {
        "sourceCutScorecardSchemaVersion": 4,
        "sourceCutScorecardThresholds": thresholds,
        "sourceCutScorecardContractPresent": has_contract,
        "sourceCutScorecardCandidates": rows,
        "sourceCutClassifierSchema": "approved_confidence_equipment_reject_note",
        "sourceCutMovementTopologyRequired": movement_topology is not None,
        "sourceCutSelectionPolicy": "progressive_multiscale_stable_level_then_score",
        "sourceCutCandidates": source_cut_candidates_payload(candidates),
    }
    if not passing:
        return LoopRanking(
            score=0.0,
            reasons=["source_candidate_scorecard_no_passing_candidate"],
            raw_response=raw,
            payload={
                **base_payload,
                "score": 0.0,
                "modelScore": 0.0,
            },
            model_score=0.0,
        )

    selected, selected_row = min(
        passing,
        key=lambda item: (
            -(_cut_scorecard_quality(item[1])[0] or 0.0) if rank_completeness else 0.0,
            -(_cut_scorecard_quality(item[1])[1] or 0.0) if rank_endpoints else 0.0,
            source_cut_candidate_duration(item[0]),
            -float(item[1]["score"]),
            -float(item[0].window.end_seconds),
        ),
    )
    score = float(selected_row["score"])
    note = ('source_pair_measured_completion_passed' if selected_row.get('pairedCompletionCriterion') is True
            else str(selected_row.get("note") or "source_candidate_scorecard_passed"))
    return LoopRanking(
        score=score,
        reasons=[note, "source_candidate_scorecard_passed", "source_candidate_window_choice"],
        raw_response=raw,
        payload={
            **base_payload,
            "score": score,
            "modelScore": score,
            "selectedCandidateId": selected.candidate_id,
            "selected_section_start_seconds": selected.window.start_seconds,
            "selected_section_end_seconds": selected.window.end_seconds,
            "selectedScorecard": selected_row,
        },
        model_score=score,
    )


def parse_source_cut_candidate_choice(
    raw: str,
    candidates: list[SourceCutCandidate],
    *,
    has_contract: bool = True,
    exercise_motion_contract: dict[str, Any] | None = None,
    required_equipment: str = "none",
    require_identity_evidence: bool = False,
    equipment_timing_requirement_ids: list[str] | None = None,
    source_time_offset_seconds: float = 0.0,
) -> LoopRanking | None:
    payload = extract_json_object_with_trailing_repair(raw)
    if not isinstance(payload, dict):
        return None
    if len(candidates) == 1:
        # Each source-cut request contains exactly one candidate. Some vision
        # models nevertheless echo a timestamp token (for example
        # ``3680STO3952S``) in the JSON id field instead of the supplied short
        # candidate id. The request boundary is authoritative here, so retain
        # the reported value for diagnostics and bind the response to the only
        # candidate that was actually shown. Never do this for batch reviews,
        # where an incorrect id would be ambiguous.
        expected_candidate_id = normalize_source_cut_candidate_id(
            candidates[0].candidate_id
        )
        for candidate_payload in source_cut_scorecard_candidate_payloads(payload):
            reported_candidate_id = normalize_source_cut_candidate_id(
                candidate_payload.get("id")
                or candidate_payload.get("candidate_id")
                or candidate_payload.get("candidateId")
            )
            if reported_candidate_id != expected_candidate_id:
                candidate_payload["reportedCandidateId"] = reported_candidate_id
                candidate_payload["id"] = expected_candidate_id
                candidate_payload.pop("candidate_id", None)
                candidate_payload.pop("candidateId", None)
    if not source_cut_scorecard_payload_has_valid_confidence(payload):
        return None
    discrete_action = (
        isinstance(exercise_motion_contract, dict)
        and contract_completion_mode(exercise_motion_contract)
        in {"return_to_start", "distinct_end_state", "alternating_pair"}
    )
    action_definition_unresolved = bool(
        discrete_action
        and exercise_motion_action_definition_review_reason(exercise_motion_contract) is not None
    )
    unresolved_action_review_ids: set[str] = set()
    if action_definition_unresolved:
        for row in source_cut_scorecard_candidate_payloads(payload):
            if row.get("approved") is True:
                unresolved_action_review_ids.add(normalize_source_cut_candidate_id(
                    row.get("id") or row.get("candidate_id") or row.get("candidateId")
                ))
                row["approved"] = False
                row["reject"] = list(dict.fromkeys([
                    *payload_string_list(row.get("reject")),
                    "unclear",
                ]))
    if require_identity_evidence:
        from .source_review_authority import evidence_text
        for row in source_cut_scorecard_candidate_payloads(payload):
            if row.get("approved") is True and (
                row.get("identityMatch") != "match" or not evidence_text(row.get("identityEvidence"))
            ):
                row["approved"] = False
                row["reject"] = list(dict.fromkeys([*payload_string_list(row.get("reject")), "unclear"]))
    ranking = build_source_cut_scorecard_ranking(
        payload,
        candidates,
        has_contract=has_contract,
        raw=raw,
        movement_topology=movement_topology_from_contract(exercise_motion_contract),
        required_equipment=required_equipment,
        equipment_timing_requirement_ids=equipment_timing_requirement_ids,
        source_time_offset_seconds=source_time_offset_seconds,
    )
    if (
        ranking is not None
        and action_definition_unresolved
    ):
        ranking_payload = dict(ranking.payload or {})
        rows = ranking_payload.get("sourceCutScorecardCandidates")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                row["passed"] = False
                if str(row.get("id") or "") in unresolved_action_review_ids:
                    row["rejectionReasons"] = ["source_cut_action_definition_unresolved"]
                else:
                    row["rejectionReasons"] = dedupe_text([
                        *(row.get("rejectionReasons") or []),
                        "source_cut_action_definition_unresolved",
                    ])
        ranking_payload["sourceCutActionDefinitionUnresolved"] = True
        ranking = replace(
            ranking,
            score=0.0,
            reasons=dedupe_text([
                *ranking.reasons,
                "source_cut_scorecard_action_phase_evidence_unresolved",
            ]),
            payload=ranking_payload,
            model_score=0.0,
        )
    if ranking is not None and require_identity_evidence:
        from .source_review_authority import SOURCE_REVIEW_AUTHORITY_VERSION
        ranking = replace(ranking, payload={**(ranking.payload or {}),
            "sourceReviewAuthorityVersion": SOURCE_REVIEW_AUTHORITY_VERSION})
    return ranking


def dedupe_text(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def ranking_from_manifest(payload: dict[str, Any]) -> LoopRanking:
    reasons = payload.get("reasons")
    return LoopRanking(
        score=float(payload.get("score") or 0.0),
        reasons=[str(reason) for reason in reasons] if isinstance(reasons, list) else [],
        raw_response=str(payload["rawResponse"]) if payload.get("rawResponse") is not None else None,
        payload=payload.get("payload") if isinstance(payload.get("payload"), dict) else None,
        model_score=parse_optional_float(payload.get("modelScore")),
        continuity_score=parse_optional_float(payload.get("continuityScore")),
        continuity_metrics=payload.get("continuityMetrics") if isinstance(payload.get("continuityMetrics"), dict) else None,
    )
