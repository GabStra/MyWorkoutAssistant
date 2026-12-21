"""Shared source-stage support observation and readiness owner.

Both the staged wave and the legacy bake must establish exact-cut support
evidence before an expensive reconstruction attempt.  This module owns the
single bounded observation chain:

* coarse ``observe_body_support``,
* cached dense sole review re-derivation,
* exact-cut foot contact timeline observation,
* one bounded stationary-sole interval review when still unresolved,
* ``pre_reconstruction_source_support_readiness`` after every refresh.

The caller owns contract rejection routing.  Storage failures are re-raised;
observer/tool failures are returned so the caller can route them to source
evidence instead of mislabelling them as geometry failures.
"""
from __future__ import annotations

import hashlib
import shutil
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from exercise_motion_pkg.reconstruction_compat import loads_reconstruction_metadata
from exercise_motion_pkg.feco_review import configured_home as feco_home
from exercise_motion_pkg.storage import is_storage_failure, require_storage_reserve

SOURCE_SUPPORT_STAGE_POLICY_VERSION = 1
SELECTED_NEGATIVE_SUPPORT_REVIEW_FILENAME = "selected_negative_support_review.json"


def _attach_selected_negative_support_review(
    candidate_workspace: Path, evidence: dict[str, Any],
) -> str | None:
    """Attach the operator-selected receipt, not a model response or search result.

    Once cached, a conflicting selection fails closed; ordinary observation
    cannot replace or remove an independently reviewed finding.
    """
    path = candidate_workspace / "segment_detection" / SELECTED_NEGATIVE_SUPPORT_REVIEW_FILENAME
    try:
        review = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        evidence["reviewedNegativeSupport"] = None
        return "selected_negative_support_review_unreadable"

    # This selection format represents a bilateral review. A dropped or renamed
    # physical side must not silently narrow the scope of the review.
    feet = review.get("feet") if isinstance(review, dict) else None
    if not isinstance(feet, dict) or set(feet) != {"left", "right"}:
        evidence["reviewedNegativeSupport"] = None
        return "selected_negative_support_review_invalid_sides"
    if "reviewedNegativeSupport" in evidence:
        if evidence["reviewedNegativeSupport"] != review:
            evidence["reviewedNegativeSupport"] = None
            return "selected_negative_support_review_conflict"
        return None
    evidence["reviewedNegativeSupport"] = review
    return "selected_negative_support_review_attached"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_review_failure(exc: Exception) -> dict[str, str]:
    """Keep a small failure diagnostic without retaining request payloads."""
    raw = str(exc).splitlines()[0].strip()
    if (len(str(exc)) > 512
            or any(marker in raw.casefold() for marker in (
                "prompt", "frame_paths", "data:image", "image_base64",
            ))):
        message = "[omitted potentially payload-bearing exception detail]"
    else:
        message = re.sub(
            r"(?i)\b(authorization|bearer|token|api[_ -]?key|password)\b\s*[:=]?\s*[^\s,;]+",
            r"\1=[redacted]",
            raw,
        )[:240]
    return {"exceptionType": type(exc).__name__, "exceptionMessage": message}


def _pose_reference_receipt_from_workspace(candidate_workspace: Path):
    """Return the canonical pose receipt path/SHA selected by normal phase metadata."""
    segment_detection = Path(candidate_workspace) / "segment_detection"
    candidates = []
    for path, key in (
        (segment_detection / "exact_source_phase_validation.json", "metrics"),
        (segment_detection / "segment_selection.json", "exactSourcePhaseValidation"),
    ):
        try:
            payload = loads_reconstruction_metadata(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        metrics = payload.get(key) if isinstance(payload, dict) else None
        if isinstance(metrics, dict):
            candidates.append(metrics)
    if not candidates:
        return None, None
    def policy_version(item):
        try:
            return int(item.get("validationPolicyVersion") or 0)
        except (TypeError, ValueError):
            return 0

    metrics = max(candidates, key=policy_version)
    reference_path = metrics.get("sourcePoseReferencePath")
    reference_sha = metrics.get("sourcePoseReferenceSha256")
    if not reference_path and not reference_sha:
        return None, None
    if reference_path:
        path = Path(reference_path).expanduser()
        if not path.is_absolute():
            path = Path(candidate_workspace) / path
        reference_path = path.resolve()
    else:
        # A partial explicit binding must fail closed in the consumer.
        reference_path = Path("").resolve()
    return reference_path, str(reference_sha) if reference_sha else None


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Write a source receipt without leaving a partial file behind."""
    require_storage_reserve(path, reserve_bytes=64 * 1024**2)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    for attempt in range(5):
        try:
            temporary.replace(path)
            break
        except PermissionError:
            # Windows readers can briefly deny replacement of the checkpoint.
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def contact_timeline_repair_key(
    source_video_sha256: str,
    source_pose: Any,
    support_evidence: dict[str, Any],
) -> str:
    """Stable identity for one bounded contact-timeline repair attempt."""
    from exercise_motion_pkg import body_support_observation

    evidence_identity = {
        key: value for key, value in support_evidence.items()
        if key != "bodySupportObservation"
    }
    body_observation = support_evidence.get("bodySupportObservation")
    if isinstance(body_observation, dict):
        evidence_identity["bodySupportObservation"] = {
            key: value for key, value in body_observation.items()
            if key not in {"contactTimeline", "contactTimelineRepairEvidenceKey",
                           "contactTimelineAttempt"}
        }
    payload = {
        "policyVersion": body_support_observation.CONTACT_TIMELINE_POLICY_VERSION,
        "cropPolicy": body_support_observation.CONTACT_TIMELINE_CROP_POLICY,
        "sourceVideoSha256": source_video_sha256,
        "sourcePose": source_pose,
        "sourceFootSupportEvidence": evidence_identity,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def refresh_cached_foot_pose_binding(
    evidence, source_video, source_pose, *, camera_normal=None, depth_alignment=None,
):
    """Refresh stale classification or reassociate changed source-pose identity."""
    from exercise_motion_pkg import foot_contact_observation as fco

    patch = (evidence or {}).get('footPatchEvidence')
    if not fco.foot_patch_pose_binding_failure(patch, source_pose):
        return evidence, {'refreshed': False, 'reason': 'binding_current_or_not_required'}
    observations = fco.load_cached_foot_landmarks(Path(source_video))
    if observations is None:
        return evidence, {'refreshed': False, 'reason': 'raw_landmark_cache_unavailable'}
    refreshed = fco.add_observed_foot_contacts(
        evidence, observations, source_pose, camera_normal, depth_alignment,
        source_video_path=Path(source_video))
    if (refreshed.get('footPatchEvidence') or {}).get('available') is not True:
        return evidence, {'refreshed': False, 'reason': 'reclassification_unavailable'}
    failure = fco.foot_patch_pose_binding_failure(
        refreshed.get('footPatchEvidence'), source_pose)
    if failure:
        return evidence, {'refreshed': False, 'reason': failure}
    return refreshed, {'refreshed': True, 'bindingFailure': failure}


def reclassify_source_foot_contacts_from_timeline(
    support_evidence: dict[str, Any],
    timeline: dict[str, Any],
    source_video: Path,
    source_pose: dict[str, Any],
) -> dict[str, Any]:
    """Apply a newly observed exact-source timeline before persisting foot states."""
    from exercise_motion_pkg import body_support_observation as bso
    from exercise_motion_pkg import foot_contact_observation as fco

    digest = str(support_evidence.get("sourceVideoSha256") or "")
    if (source_pose is None or not source_video.is_file()
            or not bso.validated_body_support_contact_timeline(
                timeline, expected_video_sha256=digest)):
        return support_evidence

    # The nested body-support receipt may have a separate status. Pass the
    # validated point timeline directly to the classifier without rewriting it.
    original_observation = support_evidence.get("bodySupportObservation")
    classifier_input = dict(support_evidence)
    # A bounded endpoint review is not an exhaustive review of both feet.
    # Retain exact-cut discovery context for the unreviewed region; only
    # the new point timeline can supply new observed contact there.
    # Regional rows establish visible contact, but the reviewed support
    # surface is also needed to classify independent toe material tracks.
    regional_foot = any(row.get('contactRegion') == 'foot'
                        for row in timeline.get('samples') or [])
    preserve_review_context = ((regional_foot or support_evidence.get('sourcePoseDistalAnklePolicyVersion') == 1)
                               and isinstance(original_observation, dict)
                               and original_observation.get('sourceVideoSha256') == digest
                               and bso.validated_body_support_answer(original_observation) is not None)
    updated_observation = ({**original_observation, 'contactTimeline': timeline}
                           if preserve_review_context else original_observation)
    classifier_input["bodySupportObservation"] = updated_observation if preserve_review_context else timeline
    refreshed = fco.add_observed_foot_contacts(
        classifier_input, fco.observe_foot_landmarks(source_video), source_pose,
        source_video_path=source_video,
    )
    if updated_observation is not None:
        refreshed["bodySupportObservation"] = updated_observation
    return refreshed


def dense_sole_review_is_source_bound(
    support_evidence: dict[str, Any],
    review: dict[str, Any],
) -> bool:
    """A dense review may only re-derive evidence for its exact source cut."""
    digest = str(support_evidence.get("sourceVideoSha256") or "")
    patch = support_evidence.get("footPatchEvidence") or {}
    frame_count = patch.get("sourceFrameCount")
    return bool(
        digest
        and str(review.get("sourceVideoSha256") or "") == digest
        and patch.get("sourceVideoSha256") == digest
        and patch.get("available") is True
        and type(frame_count) is int
        and frame_count > 0
        and review.get("sourceFrameCount") == frame_count
    )


def refresh_source_foot_contacts_from_dense_sole_review(
    support_evidence: dict[str, Any],
    source_video: Path,
    source_pose: dict[str, Any],
) -> dict[str, Any] | None:
    """Derive contacts and material proof from a source-bound dense sole review.

    The dense review owns native-frame visual sole facts; the shared foot
    classifier owns the derived contacts and their material corroboration. Run
    that derivation before readiness/admission so the source decision consumes
    exactly the evidence the bake stage would otherwise discover later. Cached
    landmarks are reused when available.
    """
    from exercise_motion_pkg import foot_contact_observation as fco

    review = support_evidence.get("stationarySoleIntervalReview")
    if (source_pose is None or not isinstance(review, dict)
            or not dense_sole_review_is_source_bound(support_evidence, review)
            or not source_video.is_file()):
        return None
    observations = fco.observe_foot_landmarks(source_video)
    if observations.get("available") is not True:
        return None
    refreshed = fco.add_observed_foot_contacts(
        dict(support_evidence), observations, source_pose,
        source_video_path=source_video,
    )
    if (refreshed.get("footPatchEvidence") or {}).get("available") is not True:
        return None
    return refreshed




def _validated_contact_timeline(observed, *, source_video_sha256):
    """Return the validated contact timeline carried by one observation, if any."""
    from exercise_motion_pkg import body_support_observation as bso

    if not isinstance(observed, dict):
        return None
    timeline = observed.get("contactTimeline")
    if not isinstance(timeline, dict):
        return None
    if bso.validated_body_support_contact_timeline(
            timeline, expected_video_sha256=source_video_sha256) is None:
        return None
    return timeline


def _timeline_request_identity(timeline):
    """Identity that binds a timeline to one exact, source-pose review request."""
    try:
        policy_version = int(timeline.get("policyVersion"))
    except (TypeError, ValueError):
        policy_version = None
    return (
        str(timeline.get("requestSha256") or ""),
        str(timeline.get("reviewIdentity") or ""),
        policy_version,
    )


def _complete_timeline_keys(observed, *, source_video_sha256):
    """Return verified, source-bound, complete ``contactTimeline*`` entries."""
    from exercise_motion_pkg import body_support_observation as bso

    if not isinstance(observed, dict):
        return {}
    complete = {}
    for key, value in observed.items():
        if not (key.startswith("contactTimeline") and isinstance(value, dict)):
            continue
        if bso.body_support_contact_timeline_is_complete(
                value, expected_video_sha256=source_video_sha256):
            complete[key] = value
    return complete


def _prior_evidence_with_complete_timeline(candidates, *, source_video_sha256):
    """Return the first prior receipt whose evidence carries a complete timeline."""
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        digest = str(candidate.get("sourceVideoSha256") or "")
        if digest and digest.casefold() != source_video_sha256.casefold():
            # A stale receipt for another cut is never a merge authority.
            continue
        if _complete_timeline_keys(
                candidate.get("bodySupportObservation"),
                source_video_sha256=source_video_sha256):
            return candidate
    return None


def _merge_exact_source_support_evidence(
    existing, incoming, *, source_video_sha256,
):
    """Merge refreshed evidence into a receipt without downgrading its timeline.

    Incoming evidence owns every non-timeline field. The one authoritative fact
    that survives an incomplete refresh is a verified, source-bound, *complete*
    contact timeline. That timeline is replaced only by a complete one; an
    incomplete refresh with the same review-request identity is merged into the
    receipt while its complete coverage is kept. An incomplete refresh for a
    different request identity is current evidence, so it supersedes the stale
    complete timeline rather than being spliced into it.

    Returns the evidence to persist, or ``None`` to fail closed.
    """
    from exercise_motion_pkg import body_support_observation as bso

    if not isinstance(incoming, dict):
        return None
    if (str(incoming.get("sourceVideoSha256") or "").casefold()
            != source_video_sha256.casefold()):
        # Evidence bound to a different cut must never populate this receipt.
        return None
    incoming_observed = incoming.get("bodySupportObservation")
    if (isinstance(incoming_observed, dict)
            and incoming_observed.get("sourceVideoSha256")
            and str(incoming_observed.get("sourceVideoSha256")).casefold()
            != source_video_sha256.casefold()):
        # A nested observation for another cut is stale evidence, not a
        # refresh: fail closed instead of presenting it as current.
        return None

    if not isinstance(existing, dict) or not existing:
        return dict(incoming)
    existing_digest = str(existing.get("sourceVideoSha256") or "")
    if existing_digest and existing_digest.casefold() != source_video_sha256.casefold():
        # Never merge different source fingerprints; the current evidence
        # supersedes the stale receipt instead of being combined with it.
        return dict(incoming)

    protected = _complete_timeline_keys(
        existing.get("bodySupportObservation"),
        source_video_sha256=source_video_sha256)
    if not protected:
        return dict(incoming)

    incoming_timeline = _validated_contact_timeline(
        incoming_observed, source_video_sha256=source_video_sha256)
    if (incoming_timeline is not None
            and bso.body_support_contact_timeline_is_complete(
                incoming_timeline, expected_video_sha256=source_video_sha256)):
        # A verified complete refresh supersedes the persisted timelines.
        return dict(incoming)

    if (incoming_timeline is not None
            and _timeline_request_identity(incoming_timeline)
            != _timeline_request_identity(next(iter(protected.values())))):
        # Never merge timelines from different review requests. The incoming
        # evidence is current for its own request, so it replaces the now-stale
        # complete timeline instead of being presented alongside it.
        return dict(incoming)

    # Same request identity (or no readable incoming timeline): keep the
    # authoritative complete timeline while refreshing every non-timeline
    # field. An incomplete refresh must never erase complete coverage or claim
    # it as complete itself.
    merged = dict(incoming)
    if isinstance(incoming_observed, dict):
        merged_observed = {
            key: value for key, value in incoming_observed.items()
            if not key.startswith("contactTimeline")
        }
    else:
        merged_observed = {
            key: value for key, value in (existing.get("bodySupportObservation") or {}).items()
            if not key.startswith("contactTimeline")
        }
    merged_observed.update(protected)
    merged_observed["sourceVideoSha256"] = source_video_sha256
    merged["bodySupportObservation"] = merged_observed
    return merged


def persist_exact_source_support_evidence(
    candidate_workspace: Path,
    source_video_sha256: str,
    support_evidence: dict[str, Any],
) -> bool:
    """Persist refreshed evidence only into artifacts bound to the exact cut."""
    segment_detection = candidate_workspace / "segment_detection"
    validation_path = segment_detection / "exact_source_phase_validation.json"
    try:
        validation = loads_reconstruction_metadata(
            validation_path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return False
    metrics = validation.get("metrics") if isinstance(validation, dict) else None
    if (not isinstance(metrics, dict)
            or str(metrics.get("sourceVideoSha256") or "").casefold()
            != source_video_sha256.casefold()
            or str(support_evidence.get("sourceVideoSha256") or "").casefold()
            != source_video_sha256.casefold()):
        return False

    selection_path = segment_detection / "segment_selection.json"
    try:
        selection = loads_reconstruction_metadata(
            selection_path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        selection = None
    selected_metrics = (selection.get("exactSourcePhaseValidation")
                        if isinstance(selection, dict) else None)
    if (isinstance(selected_metrics, dict)
            and str(selected_metrics.get("sourceVideoSha256") or "").casefold()
            != source_video_sha256.casefold()):
        # The loader may prefer this newer receipt over exact validation. Never
        # persist to only one side and then let the downstream loader select a
        # different cut's metrics.
        return False

    # Prefer a prior receipt that still carries a verified complete timeline so
    # an incomplete refresh cannot downgrade either artifact. Fall back to the
    # canonical validation receipt when no complete timeline exists anywhere.
    prior_candidates = [metrics.get("sourceFootSupportEvidence")]
    if isinstance(selected_metrics, dict):
        prior_candidates.append(selected_metrics.get("sourceFootSupportEvidence"))
    prior = _prior_evidence_with_complete_timeline(
        prior_candidates, source_video_sha256=source_video_sha256)
    if prior is None:
        prior = prior_candidates[0]
    # A model refresh is not authorized to discard independent reviewed evidence.
    for candidate in prior_candidates:
        if (isinstance(candidate, dict)
                and candidate.get("sourceVideoSha256") == source_video_sha256
                and "reviewedNegativeSupport" in candidate):
            support_evidence = dict(support_evidence)
            support_evidence.setdefault("reviewedNegativeSupport", candidate["reviewedNegativeSupport"])
            if support_evidence["reviewedNegativeSupport"] != candidate["reviewedNegativeSupport"]:
                return False
    merged = _merge_exact_source_support_evidence(
        prior, support_evidence, source_video_sha256=source_video_sha256)
    if merged is None:
        return False

    metrics["sourceFootSupportEvidence"] = merged
    if isinstance(selected_metrics, dict):
        selected_metrics["sourceFootSupportEvidence"] = merged
        # This artifact can outrank exact validation in the loader, so update it
        # first. A later validation-write failure still leaves one reusable,
        # exact-hash-bound copy for downstream stages.
        write_json_atomic(selection_path, selection)
    write_json_atomic(validation_path, validation)
    if not _persist_body_support_timeline_cache(
            candidate_workspace, source_video_sha256, support_evidence):
        return False
    return True


def _persist_body_support_timeline_cache(
    candidate_workspace: Path,
    source_video_sha256: str,
    support_evidence: dict[str, Any],
) -> bool:
    """Keep the latest validated timeline available to later support refreshes.

    The source-phase receipt and body-support observer cache are separate inputs
    to baking. A later coarse observation can be selected from the latter and
    replace a timeline-bearing observation from the former, so carry only the
    exact-hash-validated timeline into the observer cache before fit begins.
    """
    from exercise_motion_pkg import body_support_observation as bso

    observation = support_evidence.get("bodySupportObservation")
    if (not isinstance(observation, dict)
            or str(observation.get("sourceVideoSha256") or "").casefold()
            != source_video_sha256.casefold()
            or observation.get("policyVersion") != bso.POLICY_VERSION
            or bso.validated_body_support_answer(observation) is None):
        return True
    timeline = observation.get("contactTimeline")
    if not isinstance(timeline, dict):
        return True
    if not bso.validated_body_support_contact_timeline(
            timeline, expected_video_sha256=source_video_sha256):
        return False
    incoming_complete = bso.body_support_contact_timeline_is_complete(
        timeline, expected_video_sha256=source_video_sha256)

    cache_dir = candidate_workspace / "segment_detection" / "body_support"
    base_name = f"body-support-{source_video_sha256}-v{bso.POLICY_VERSION}"
    cache_paths = [cache_dir / f"{base_name}.json", cache_dir / f"{base_name}-labeled.json"]
    for cache_path in cache_paths:
        if cache_path.name.endswith("-labeled.json") and not cache_path.exists():
            continue
        try:
            cached = loads_reconstruction_metadata(
                cache_path.read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            cached = dict(observation)
        except ValueError:
            if cache_path.name.endswith("-labeled.json"):
                continue
            cached = dict(observation)
        except OSError:
            return False
        if not isinstance(cached, dict):
            return False
        if (str(cached.get("sourceVideoSha256") or "").casefold()
                != source_video_sha256.casefold()
                or cached.get("policyVersion") != bso.POLICY_VERSION):
            return False
        if bso.validated_body_support_answer(cached) is None:
            # An invalid observer cache remains retryable; the standard cache
            # is seeded below from the already-validated exact-source answer.
            if cache_path.name.endswith("-labeled.json"):
                continue
            cached = dict(observation)
        else:
            cached = dict(cached)
        prior_timeline = next(
            (value for key, value in cached.items()
             if key.startswith("contactTimeline") and isinstance(value, dict)),
            None,
        )
        if (not incoming_complete
                and bso.body_support_contact_timeline_is_complete(
                    prior_timeline, expected_video_sha256=source_video_sha256)):
            # A transient partial observation must never downgrade a complete
            # persisted timeline. The producer still wrote its per-batch
            # checkpoints, so the missing batch remains retryable.
            continue
        for key in tuple(cached):
            if key.startswith("contactTimeline"):
                cached.pop(key, None)
        for key, value in observation.items():
            if key.startswith("contactTimeline"):
                cached[key] = value
        write_json_atomic(cache_path, cached)
    return True


def source_support_readiness_route(readiness: dict[str, Any]) -> tuple[str, list[str]]:
    """Route contact-evidence gaps to retained-source review.

    Even a same-time disagreement between contact observers is a conflict in
    evidence, not a verified contract violation. Source rejection remains owned
    by the independent source/contract gates. Older payloads are unresolved.
    """
    reasons_value = readiness.get("rejectionReasons") if isinstance(readiness, dict) else None
    reasons = [str(reason) for reason in reasons_value or [] if str(reason).strip()]
    status = (str(readiness.get("status") or "").strip().casefold()
              if isinstance(readiness, dict) else "")
    if status == "ready" or (isinstance(readiness, dict) and readiness.get("passed") is True):
        return "ready", reasons
    if not reasons:
        reasons = ["source_support_contact_evidence_incomplete"]
    return "incomplete", reasons


def _reconstruction_only_pending_support_is_valid(
    stage: dict[str, Any], *, selected_video: Path, source_pose_reference_path: Path,
    contract: dict[str, Any],
) -> bool:
    """Allow raw reconstruction for typed, source-bound unknown contacts only.

    This does not promote contract evidence or readiness. It is a narrow entry
    route to the normal inference stage; the downstream support gate remains
    responsible for qualification before any bake or export.
    """
    if isinstance(stage, dict) and "footReconstructionHypotheses" in stage:
        return validated_foot_reconstruction_hypotheses(
            stage, source_pose_reference_path.parent.parent, selected_video, contract,
        ) is not None
    if (not isinstance(stage, dict)
            or stage.get("reconstructionOnlyPendingInference") is not True
            or stage.get("contradiction") is True
            or stage.get("timelineError") is not None
            or stage.get("contractInsufficient") is not True):
        return False
    status = stage.get("contractStatus")
    readiness = stage.get("readiness")
    if (not isinstance(status, dict)
            or status.get("status") != "insufficient_evidence"
            or not isinstance(readiness, dict)):
        return False
    failures = status.get("failures")
    contract_pending = status.get("pendingInferenceRequirements")
    pending = stage.get("pendingInferenceRequirements")
    if (not isinstance(failures, list) or not failures
            or not isinstance(contract_pending, list) or not contract_pending
            or not isinstance(pending, list) or not pending):
        return False
    video_path = Path(selected_video).expanduser().resolve()
    pose_path = Path(source_pose_reference_path).expanduser().resolve()
    if not video_path.is_file() or not pose_path.is_file():
        return False
    video_sha = hashlib.sha256(video_path.read_bytes()).hexdigest()
    pose_sha = hashlib.sha256(pose_path.read_bytes()).hexdigest()

    def valid_unobserved_requirement(item: Any) -> bool:
        if not isinstance(item, dict):
            return False
        requirement = item.get("requirement")
        is_foot_inference = item.get("kind") == "required_foot_ground_material_inference"
        states = item.get("observedPatchStates") if is_foot_inference else item.get("observedStates")
        return bool(
            isinstance(requirement, dict)
            and requirement.get("region")
            and requirement.get("side") in {"left", "right", "center", "both", "either"}
            and item.get("sourceVideoSha256") == video_sha
            and item.get("sourcePoseReferenceSha256") == pose_sha
            and item.get("sourceApproval") is False
            and item.get("geometryApproval") is False
            and isinstance(states, list)
            and "unknown" in states
            and not {"no_contact", "airborne"}.intersection(states)
            and (
                is_foot_inference
                or (isinstance(item.get("reviewContactIds"), list)
                    and bool(item.get("reviewContactIds")))
            )
        )

    # Every contract failure must map to one current, source-bound contract
    # requirement. The normal source-stage owner uses this exact failure form.
    requirements = [item.get("requirement") for item in contract_pending if isinstance(item, dict)]
    expected_failures = {
        f"required_{item.get('region')}_{item.get('side')}_support_unobserved"
        for item in requirements if isinstance(item, dict)
    }
    if (len(requirements) != len(contract_pending)
            or len(set(str(value) for value in failures)) != len(failures)
            or set(failures) != expected_failures
            or not all(valid_unobserved_requirement(item) for item in contract_pending)):
        return False
    if not all(any(item.get("requirement") == requirement for item in pending)
               for requirement in requirements):
        return False

    evidence = stage.get("evidence")
    if not isinstance(evidence, dict):
        return False
    from exercise_motion_pkg.source_metrics import source_pose_support_contract_fingerprint

    if (evidence.get("sourceVideoSha256") != video_sha
            or evidence.get("sourcePoseSupportEvidencePolicyVersion") != 3
            or evidence.get("sourcePoseSupportContractFingerprint")
            != source_pose_support_contract_fingerprint(contract)):
        return False
    pose_reference = None
    try:
        pose_reference = json.loads(pose_path.read_text(encoding="utf-8-sig"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return False
    pose_payload = pose_reference.get("pose") if isinstance(pose_reference, dict) else None
    if (not isinstance(pose_payload, dict)
            or pose_reference.get("sourceVideoSha256") != video_sha
            or not isinstance(pose_payload.get("frames"), list)
            or not pose_payload.get("frames")):
        return False
    patch = evidence.get("footPatchEvidence") or {}
    foot_pending = [item for item in pending if isinstance(item, dict)
                    and item.get("kind") == "required_foot_ground_material_inference"]
    if not foot_pending:
        return readiness.get("passed") is True

    from exercise_motion_pkg.support_answers import validated_body_support_answer, validated_body_support_contact_timeline
    from exercise_motion_pkg.foot_contact_observation import POLICY_VERSION as FOOT_PATCH_POLICY_VERSION
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    from exercise_motion_pkg.source_frame_clock import (
        load_verified_source_frame_clock, source_frame_clock_path_for_video,
        verified_review_frame_rows,
    )
    from exercise_motion_pkg.source_support_tracking import FOOT_MATERIAL_POLICY_VERSION
    observation = evidence.get("bodySupportObservation")
    answer = validated_body_support_answer(observation)
    if (not isinstance(observation, dict)
            or observation.get("sourceVideoSha256") != video_sha
            or evidence.get("sourceVideoSha256") != video_sha
            or not isinstance(answer, dict)):
        return False
    timeline = validated_body_support_contact_timeline(observation, expected_video_sha256=video_sha) or []
    if any(row.get("contactState") in {"airborne", "no_contact"}
           and row.get("visible") is True
           and row.get("landmark", "foot") == "foot" for row in timeline):
        return False
    pose_payload_sha = _canonical_source_pose_sha256(pose_payload)
    clock_path = source_frame_clock_path_for_video(video_path)
    if not clock_path.is_file():
        return False
    clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
    try:
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=video_path)
    except (OSError, TypeError, ValueError):
        return False
    clock_frames = clock.get("frames")
    frame_count = clock.get("outputFrameCount")
    if (type(frame_count) is not int or frame_count <= 0
            or not isinstance(clock_frames, list) or len(clock_frames) != frame_count
            or patch.get("available") is not True
            or patch.get("policyVersion") != FOOT_PATCH_POLICY_VERSION
            or patch.get("materialStationarityPolicyVersion") != FOOT_MATERIAL_POLICY_VERSION
            or patch.get("sourceVideoSha256") != video_sha
            or patch.get("sourcePoseVideoSha256") != video_sha
            or patch.get("sourcePosePayloadSha256") != pose_payload_sha
            or patch.get("sourcePoseFrameCount") != len(pose_payload["frames"])
            or patch.get("sourceFrameCount") != frame_count
            or len(patch.get("sourceTimesSec") or []) != frame_count):
        return False
    try:
        from math import isclose

        exposure_rows = verified_review_frame_rows(
            clock, expected_video_path=video_path, frame_ordinals=list(range(frame_count)),
        )
        if len(exposure_rows) != frame_count or any(
            not isclose(float(patch["sourceTimesSec"][index]), float(row["outputPtsSec"]),
                        abs_tol=1e-6, rel_tol=0.)
            for index, row in enumerate(exposure_rows)
        ):
            return False
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return False

    required_foot: dict[tuple[str, str, str], dict[str, Any]] = {}
    for requirement in ((contract.get("bodySupportRequirements") or {}).get("required") or []):
        if (not isinstance(requirement, dict)
                or requirement.get("region") != "foot"
                or requirement.get("surface") not in {"ground", "floor"}
                or requirement.get("side") not in {"both", "left", "right"}):
            continue
        sides = ["left", "right"] if requirement["side"] == "both" else [requirement["side"]]
        for side in sides:
            required_foot[(side, requirement["surface"], requirement.get("contactMode", "stationary"))] = {
                "region": "foot", "side": side,
                "surface": requirement["surface"],
                "contactMode": requirement.get("contactMode", "stationary"),
            }
    readiness_passed = readiness.get("passed") is True
    readiness_reasons = readiness.get("rejectionReasons") or []
    if not readiness_passed and (not readiness_reasons or any(not isinstance(reason, str) for reason in readiness_reasons)):
        return False

    foot_pending_sides: set[str] = set()
    accounted_readiness_reasons: set[str] = set()
    feet = patch.get("feet") or {}
    for item in pending:
        if not isinstance(item, dict):
            return False
        requirement = item.get("requirement")
        if not valid_unobserved_requirement(item):
            return False
        if item.get("kind") != "required_foot_ground_material_inference":
            # Contract-level requirements may remain pending while the raw
            # reconstruction stage gathers their missing 3D evidence.
            continue
        side = requirement.get("side") if isinstance(requirement, dict) else None
        key = (side, requirement.get("surface"), requirement.get("contactMode", "stationary"))
        if (key not in required_foot
                or requirement != required_foot[key]
                or side not in {"left", "right"}
                or side in foot_pending_sides
                or item.get("sourcePosePayloadSha256") != pose_payload_sha
                or item.get("sourceFrameClockReceiptSha256") != clock_sha
                or item.get("footPatchEvidencePolicyVersion") != FOOT_PATCH_POLICY_VERSION
                or item.get("materialStationarityPolicyVersion") != FOOT_MATERIAL_POLICY_VERSION
                or item.get("sourceFrameCount") != frame_count
                or item.get("sourcePoseFrameCount") != len(pose_payload["frames"])):
            return False
        foot = feet.get(side)
        states = foot.get("states") if isinstance(foot, dict) else None
        if not isinstance(states, list) or len(states) != frame_count or any(
            state not in {"unknown", "toe_only", "full_sole", "heel_only"} for state in states
        ):
            return False
        unknown_indexes = [index for index, state in enumerate(states) if state == "unknown"]
        selected_unknown_indexes = [clock_frames[index].get("sourceFrameIndex") for index in unknown_indexes]
        if (not unknown_indexes
                or item.get("unknownFrameIndexes") != unknown_indexes
                or item.get("unknownSelectedSourceFrameIndexes") != selected_unknown_indexes
                or item.get("observedPatchStates") != sorted(set(states))):
            return False
        coarse_state = answer.get(f"{side}Foot")
        coarse_surface = answer.get(f"{side}FootSurface")
        if (coarse_state not in {"unknown", "stationary_full_sole", "stationary_forefoot", "supported_dorsum"}
                or coarse_surface not in {"unknown", "ground", "floor"}
                or item.get("coarseObservedState") != coarse_state
                or item.get("coarseObservedSurface") != coarse_surface):
            return False
        reasons = item.get("accountsForReadinessReasons")
        if reasons != ["source_support_contact_evidence_incomplete"]:
            return False
        accounted_readiness_reasons.update(reasons)
        foot_pending_sides.add(side)
    unresolved = set(readiness.get("unresolvedSides") or [])
    if (not readiness_passed
            and (not unresolved or not unresolved.issubset({"left", "right"})
                 or not unresolved.issubset(foot_pending_sides)
                 or not unresolved.issubset(set(readiness.get("requiredSides") or []))
                 or not set(readiness_reasons).issubset(accounted_readiness_reasons))):
        return False
    return True


def _downgrade_for_persistence_failure(readiness: dict[str, Any]) -> dict[str, Any]:
    downgraded = dict(readiness)
    downgraded.update(status="incomplete", available=False, passed=False)
    downgraded["rejectionReasons"] = list(dict.fromkeys([
        *(downgraded.get("rejectionReasons") or []),
        "source_support_evidence_persistence_unavailable",
    ]))
    return downgraded


def _generic_body_surface_review_records(
    requirements, selected_video, pose_reference, *, include_legacy_requirements=(),
):
    """Build exact-frame requests only for body regions not owned by legacy point paths."""
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video

    video = Path(selected_video).resolve()
    video_sha = hashlib.sha256(video.read_bytes()).hexdigest()
    if not isinstance(pose_reference, dict) or pose_reference.get("sourceVideoSha256") != video_sha:
        raise ValueError("generic body-region contact review pose belongs to different source video")
    pose_payload = pose_reference.get("pose")
    pose_container = pose_payload if isinstance(pose_payload, dict) else pose_reference
    pose_sha = _canonical_source_pose_sha256(pose_container)
    clock_path = source_frame_clock_path_for_video(video)
    clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
    clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    fps = float(clock.get("outputFps", 0.0))
    frames = pose_container.get("frames") or []
    if not frames or fps <= 0.0:
        raise ValueError("generic body-region contact review requires verified source pose frames and clock")
    legacy_regions = {"ankle", "foot", "knee", "hand", "pelvis", "upper_back", "head"}
    include_legacy_requirements = set(include_legacy_requirements)
    records = []
    for disposition in _BODY_SURFACE_REVIEW_DISPOSITIONS:
        for requirement in (requirements or {}).get(disposition, []):
            region = requirement["region"]
            identity = (region, requirement.get("side"),
                        requirement.get("surface", "any"),
                        requirement.get("contactMode", "stationary"))
            if region in legacy_regions and identity not in include_legacy_requirements:
                continue
            declared_side = requirement["side"]
            sides = ["left", "right"] if declared_side in {"both", "either"} else [declared_side]
            surface = requirement.get("surface", "any")
            for side in sides:
                region_side = "center" if side == "center" else side
                item = {"disposition": disposition, "declaredSide": declared_side,
                        "region": region, "side": region_side,
                        "surface": surface, "contactMode": requirement.get("contactMode", "stationary")}
                contact_id = hashlib.sha256(json.dumps(
                    {"video": video_sha, **item}, sort_keys=True, separators=(",", ":")
                ).encode()).hexdigest()[:24]
                observations = []
                for index, frame in enumerate(frames):
                    source_time = float(frame.get("sourceTimeSec", float("nan")))
                    frame_index = round(source_time * fps)
                    if abs(source_time - frame_index / fps) > 1e-6:
                        raise ValueError("canonical pose sample does not align to selected-video frame clock")
                    observations.append({
                        "sampleId": f"{contact_id}-{index}", "sourceTimeSec": source_time,
                        "sourcePoseFrameIndex": index, "sourceFrameIndex": frame_index,
                        "sourceFps": fps, "contactState": "unknown", "visible": False,
                        "surfaceId": surface,
                    })
                records.append({
                    "requirement": item,
                    "record": {
                    "schemaVersion": 1, "contactId": contact_id,
                    "bodyRegion": {"name": region, "side": region_side},
                    "contactMode": item["contactMode"],
                    "sourceEvidence": {"sourceVideoSha256": video_sha,
                                       "sourcePosePayloadSha256": pose_sha,
                                       "sourceFrameClockReceiptSha256": clock_sha,
                                       "observations": observations},
                    "patchBinding": None, "surfaceEstimate": None,
                    "geometryProvenance": None,
                    },
                })
    return records


_BODY_SURFACE_REVIEW_DISPOSITIONS = ("required", "prohibited", "discovery")


def _body_surface_review_requests(requirements, hints):
    """Merge real requirements with discovery-only hint entries.

    Hint entries live under their own disposition so validators that read only
    ``required``/``prohibited`` cannot turn a hint into a hard requirement.
    """
    requests = {
        "required": list((requirements or {}).get("required") or []),
        "prohibited": list((requirements or {}).get("prohibited") or []),
    }
    declared = {
        (item.get("region"), item.get("side"), item.get("surface", "any"),
         item.get("contactMode", "stationary"))
        for item in (*requests["required"], *requests["prohibited"])
        if isinstance(item, dict)
    }
    discovery = []
    for hint in hints:
        identity = (hint.get("region"), hint.get("side"), hint.get("surface", "any"),
                    hint.get("contactMode", "stationary"))
        if identity in declared:
            continue
        declared.add(identity)
        discovery.append(hint)
    if discovery:
        requests["discovery"] = discovery
    return requests


def _observed_body_surface_support_identity(support, record):
    """Return whether one caller-observed support surface names this record."""
    contact_id = support.get("contactId")
    if contact_id:
        return str(contact_id) == str(record.get("contactId"))
    region = record.get("bodyRegion") or {}
    observations = (record.get("sourceEvidence") or {}).get("observations") or []
    surface = observations[0].get("surfaceId") if observations else None
    return (
        support.get("region") == region.get("name")
        and support.get("side") == region.get("side")
        and support.get("surface", surface) == surface
        and str(support.get("contactMode", record.get("contactMode")))
        == str(record.get("contactMode"))
    )


def _validated_observed_body_surface_support(support):
    """Validate one caller-measured, source-bound support surface.

    The caller owns the measurement. This helper never derives a support plane
    or footprint from the pose; it only rejects malformed or non-finite input
    so an ambiguous source can never be promoted into support geometry. A
    rolling surface must carry an explicit finite footprint because a migrating
    contact is only meaningful inside a bounded support area.
    """
    import math

    if not isinstance(support, dict):
        raise ValueError("observed body-surface support must be an object")

    def finite(value, where):
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(float(value))):
            raise ValueError(f"{where} must be a finite number")
        return float(value)

    raw_normal = support.get("normal")
    if not isinstance(raw_normal, (list, tuple)) or len(raw_normal) != 3:
        raise ValueError("observed body-surface support normal must be three numbers")
    normal = [finite(component, "observed support normal") for component in raw_normal]
    length = math.sqrt(sum(component * component for component in normal))
    if abs(length - 1.0) > 1e-6:
        raise ValueError("observed body-surface support normal must be a unit vector")
    offset = finite(support.get("offsetMeters"), "observed support offsetMeters")
    contact_mode = str(support.get("contactMode") or "stationary")
    polygon = support.get("polygonWorld")
    if polygon is not None:
        if not isinstance(polygon, list) or len(polygon) < 3:
            raise ValueError("observed support polygonWorld must have at least three vertices")
        tolerance = 1e-4 * max(1.0, abs(offset))
        normalized_polygon = []
        for index, vertex in enumerate(polygon):
            if not isinstance(vertex, (list, tuple)) or len(vertex) != 3:
                raise ValueError(f"observed support polygonWorld[{index}] must be three numbers")
            point = [finite(component, f"observed support polygonWorld[{index}]")
                     for component in vertex]
            if abs(sum(n * p for n, p in zip(normal, point)) - offset) > tolerance:
                raise ValueError("observed support polygon vertex must lie on its plane")
            normalized_polygon.append(point)
        polygon = normalized_polygon
    elif contact_mode == "rolling":
        raise ValueError("rolling observed support requires a finite polygonWorld footprint")
    provenance = support.get("geometryProvenance")
    if (not isinstance(provenance, dict)
            or provenance.get("kind") not in ("inferred", "calibrated")):
        raise ValueError(
            "observed support geometryProvenance.kind must be inferred or calibrated")
    uncertainty = support.get("uncertainty")
    if not isinstance(uncertainty, dict):
        raise ValueError("observed support requires explicit uncertainty")
    normalized_uncertainty = {}
    for key in ("positionMeters", "normalRadians"):
        value = finite(uncertainty.get(key), f"observed support uncertainty {key}")
        if value < 0:
            raise ValueError(f"observed support uncertainty {key} must be non-negative")
        normalized_uncertainty[key] = value
    estimate = {"normal": normal, "offsetMeters": offset}
    if polygon is not None:
        estimate["polygonWorld"] = polygon
    return {
        "estimate": estimate,
        "geometryProvenance": dict(provenance),
        "uncertainty": normalized_uncertainty,
    }


def _attach_observed_body_surface_support(record, support):
    """Attach a caller-observed support surface to a verified observed record.

    Only the plane/footprint estimate and its provenance/uncertainty are added;
    the fitted-mesh patch binding is produced later by the geometry consumer,
    which is the only layer that owns the reconstructed body mesh.
    """
    from exercise_motion_pkg.body_surface_contacts import normalize_body_surface_contact

    if record.get("patchBinding") is not None:
        return record
    return normalize_body_surface_contact({
        **record,
        "surfaceEstimate": support["estimate"],
        "geometryProvenance": support["geometryProvenance"],
        "uncertainty": support["uncertainty"],
    })


def _observed_body_surface_support_for(record, supports):
    """Return the unique validated support surface naming ``record``, or None."""
    matches = [support for support in supports or []
               if isinstance(support, dict)
               and _observed_body_surface_support_identity(support, record)]
    if len(matches) > 1:
        raise ValueError("more than one observed support surface matches one contact")
    return _validated_observed_body_surface_support(matches[0]) if matches else None


def _unresolved_required_legacy_requirements(requirements, contract_status):
    """Return required legacy targets whose exact typed/timed check did not pass."""
    if not isinstance(contract_status, dict) or contract_status.get("status") not in {
        "insufficient_evidence", "contradicted",
    }:
        return set()
    # Feet retain their dedicated material/sole interval reviewer below.
    legacy_regions = {"ankle", "knee", "hand", "pelvis", "upper_back", "head"}
    failures = tuple(str(value) for value in contract_status.get("failures") or [])
    unresolved = set()
    for item in (requirements or {}).get("required") or []:
        if not isinstance(item, dict) or item.get("region") not in legacy_regions:
            continue
        prefix = f"required_{item.get('region')}_{item.get('side')}_support_"
        if any(value.startswith(prefix) for value in failures):
            unresolved.add((item["region"], item.get("side"),
                            item.get("surface", "any"),
                            item.get("contactMode", "stationary")))
    return unresolved


def _pending_required_foot_ground_material_inference(
    candidate_workspace: Path,
    contract: dict[str, Any],
    evidence: dict[str, Any],
    readiness: dict[str, Any],
    selected_video: Path,
    source_pose: dict[str, Any] | None,
    source_pose_reference: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Describe exact-source foot-patch uncertainty without turning it into pins."""
    requirements = (contract.get("bodySupportRequirements") or {}).get("required") or []
    ground_requirements = [item for item in requirements if isinstance(item, dict)
                           and item.get("region") == "foot"
                           and item.get("surface") in {"ground", "floor"}
                           and item.get("side") in {"both", "left", "right"}]
    reasons = list(readiness.get("rejectionReasons") or [])
    supported_readiness_reasons = {
        "source_support_contact_evidence_incomplete",
        "body_surface_contact_source_evidence_unavailable",
    }
    if (not ground_requirements
            or not reasons or any(reason not in supported_readiness_reasons for reason in reasons)
            or not isinstance(source_pose, dict)
            or not isinstance(source_pose_reference, dict)):
        return []

    from exercise_motion_pkg.support_answers import validated_body_support_answer, validated_body_support_contact_timeline
    from exercise_motion_pkg.foot_contact_observation import POLICY_VERSION as FOOT_PATCH_POLICY_VERSION
    from exercise_motion_pkg.pose_fidelity import _canonical_source_pose_sha256
    from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock, source_frame_clock_path_for_video
    from exercise_motion_pkg.source_support_tracking import FOOT_MATERIAL_POLICY_VERSION
    from exercise_motion_pkg.source_metrics import (
        SOURCE_POSE_SUPPORT_EVIDENCE_POLICY_VERSION, source_pose_support_contract_fingerprint,
    )

    video = Path(selected_video).expanduser().resolve()
    if not video.is_file():
        return []
    video_sha = hashlib.sha256(video.read_bytes()).hexdigest()
    pose = source_pose.get("pose") if isinstance(source_pose.get("pose"), dict) else source_pose
    frames = pose.get("frames") if isinstance(pose, dict) else None
    pose_sha = _canonical_source_pose_sha256(pose) if isinstance(pose, dict) else None
    if (not isinstance(frames, list) or not frames
            or source_pose_reference.get("sourceVideoSha256") != video_sha
            or source_pose_reference.get("pose") != pose
            or source_pose.get("sourceVideoSha256") not in (None, video_sha)):
        return []
    reference_path, _ = _pose_reference_receipt_from_workspace(candidate_workspace)
    if not reference_path.is_file():
        return []
    reference_sha = hashlib.sha256(reference_path.read_bytes()).hexdigest()
    _, recorded_reference_sha = _pose_reference_receipt_from_workspace(candidate_workspace)
    if recorded_reference_sha != reference_sha:
        return []

    clock_path = source_frame_clock_path_for_video(video)
    try:
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
    except (OSError, ValueError, TypeError):
        return []
    clock_sha = hashlib.sha256(clock_path.read_bytes()).hexdigest()
    patch = evidence.get("footPatchEvidence") or {}
    states_by_side = patch.get("feet") or {}
    count = clock.get("outputFrameCount")
    patch_times = patch.get("sourceTimesSec")
    clock_frames = clock.get("frames")
    try:
        patch_origin = float(patch.get("sourceTimeOriginSec"))
        output_fps = float(clock.get("outputFps", 0.))
    except (TypeError, ValueError, OverflowError):
        return []
    if (evidence.get("sourceVideoSha256") != video_sha
            or evidence.get("sourcePoseSupportEvidencePolicyVersion")
            != SOURCE_POSE_SUPPORT_EVIDENCE_POLICY_VERSION
            or evidence.get("sourcePoseSupportContractFingerprint")
            != source_pose_support_contract_fingerprint(contract)
            or patch.get("available") is not True
            or patch.get("policyVersion") != FOOT_PATCH_POLICY_VERSION
            or patch.get("materialStationarityPolicyVersion") != FOOT_MATERIAL_POLICY_VERSION
            or patch.get("sourceVideoSha256") != video_sha
            or patch.get("sourcePoseVideoSha256") != video_sha
            or patch.get("sourcePosePayloadSha256") != pose_sha
            or patch.get("sourcePoseFrameCount") != len(frames)
            or patch.get("sourceFrameCount") != count
            or type(count) is not int or count <= 0
            or not isinstance(patch_times, list) or len(patch_times) != count
            or not isinstance(clock_frames, list) or len(clock_frames) != count
            or not patch.get("sourceTimeBasis")
            or abs(float(patch.get("sourceFps", 0.)) - output_fps) > .02):
        return []
    try:
        if any(clock_frames[index].get("outputFrameIndex") != index
               or abs(float(patch_times[index]) - (patch_origin + index / output_fps)) > 1e-6
               for index in range(count)):
            return []
    except (KeyError, TypeError, ValueError, OverflowError):
        return []
    try:
        pose_origin = float(pose.get("sourceTimeOriginSec", 0.))
        pose_tolerance = float(pose.get("sourcePoseSampleBoundaryToleranceSeconds", 1. / output_fps))
        if any(abs((float(frame.get("sourceTimeSec")) - pose_origin)
                   - round((float(frame.get("sourceTimeSec")) - pose_origin) * output_fps) / output_fps)
               > pose_tolerance + 1e-6 for frame in frames):
            return []
    except (TypeError, ValueError, OverflowError):
        return []

    observation = evidence.get("bodySupportObservation")
    answer = validated_body_support_answer(observation)
    if (not isinstance(observation, dict)
            or observation.get("sourceVideoSha256") != video_sha
            or answer is None):
        return []
    timeline = validated_body_support_contact_timeline(
        observation, expected_video_sha256=video_sha,
    ) or []
    if any(row.get("contactState") in {"airborne", "no_contact"}
           and row.get("visible") is True for row in timeline
           if row.get("landmark", "foot") == "foot"):
        return []

    unresolved = readiness.get("unresolvedSides") or []
    if not unresolved or not set(unresolved).issubset({"left", "right"}):
        return []
    pending: list[dict[str, Any]] = []
    for item in ground_requirements:
        sides = ["left", "right"] if item.get("side") == "both" else [item["side"]]
        for side in sides:
            if side not in unresolved:
                continue
            foot = states_by_side.get(side)
            states = foot.get("states") if isinstance(foot, dict) else None
            if (not isinstance(states, list) or len(states) != count
                    or any(state not in {"unknown", "toe_only", "full_sole", "heel_only"}
                           for state in states)
                    or "unknown" not in states):
                return []
            coarse_state = answer.get(f"{side}Foot")
            coarse_surface = answer.get(f"{side}FootSurface")
            if (coarse_state not in {"unknown", "stationary_full_sole", "stationary_forefoot",
                                     "supported_dorsum"}
                    or coarse_surface not in {"unknown", "ground", "floor"}):
                return []
            unknown_indexes = [i for i, state in enumerate(states) if state == "unknown"]
            pending.append({
                "kind": "required_foot_ground_material_inference",
                "requirement": {"region": "foot", "side": side,
                                 "surface": item.get("surface"),
                                 "contactMode": item.get("contactMode", "stationary")},
                "sourceVideoSha256": video_sha,
                "sourcePoseReferenceSha256": reference_sha,
                "sourcePosePayloadSha256": pose_sha,
                "sourceFrameClockReceiptSha256": clock_sha,
                "footPatchEvidencePolicyVersion": FOOT_PATCH_POLICY_VERSION,
                "materialStationarityPolicyVersion": FOOT_MATERIAL_POLICY_VERSION,
                "sourceFrameCount": count,
                "sourcePoseFrameCount": len(frames),
                "unknownFrameIndexes": unknown_indexes,
                "unknownSelectedSourceFrameIndexes": [
                    clock_frames[i]["sourceFrameIndex"] for i in unknown_indexes
                ],
                "observedPatchStates": sorted(set(states)),
                "coarseObservedState": coarse_state,
                "coarseObservedSurface": coarse_surface,
                "accountsForReadinessReasons": (
                    ["source_support_contact_evidence_incomplete"]
                    if "source_support_contact_evidence_incomplete" in reasons else []
                ),
                "sourceApproval": False,
                "geometryApproval": False,
            })
    expected_sides = {
        side for item in ground_requirements
        for side in (["left", "right"] if item.get("side") == "both" else [item["side"]])
        if side in unresolved
    }
    if {item["requirement"]["side"] for item in pending} != expected_sides:
        return []
    return pending


def _connected_forefoot_prior(review, clearance, exposures):
    """Validate a supplemental regional judgment against verified cut lineage."""
    proof = clearance.get("connectedExactCutReviewEvidence") or {}
    if (not isinstance(review, dict) or review.get("schemaVersion") != 1
            or clearance.get("authority") != "connected_exact_cut_review"
            or proof.get("sourceContactPolicy") != "inferred_only"
            or any(not expected or review.get(key) != expected for key, expected in {
                "sourceVideoSha256": clearance.get("selectedSegmentSha256"),
                "exerciseMotionContractSha256": clearance.get("exerciseMotionContractSha256"),
                "connectedReviewSha256": proof.get("reviewReceiptSha256"),
                "clockSha256": exposures[0]["clockSha256"],
            }.items())
            or review.get("side") not in {"left", "right"}
            or review.get("supportRegion") != "forefoot"
            or review.get("supportAuthority") != "inferred"
            or review.get("heelClearanceAuthority") != "visible_raised_heel"):
        return None
    start, end = review.get("firstFrame"), review.get("lastFrame")
    if (type(start) is not int or type(end) is not int
            or not 0 <= start < end < len(exposures)
            or review.get("heelClearanceFrames") != [start, end]):
        return None
    return review["side"], start, end


def source_foot_reconstruction_hypotheses(
    workspace: Path, video: Path, contract: dict[str, Any], evidence: dict[str, Any],
    *, fit_only: bool = False,
) -> dict[str, Any] | None:
    """Rebuild a non-authoritative motion prior from exact-cut exposure evidence."""
    import math
    from itertools import groupby

    from exercise_motion_pkg.source_metrics import (
        SOURCE_POSE_SUPPORT_EVIDENCE_POLICY_VERSION,
        _read_connected_pinned_json,
        bind_cached_pose_association_to_verified_clock,
        body_support_contract_evidence_status,
        source_pose_support_contract_fingerprint,
        source_selection_clearance_for_workspace,
    )
    from exercise_motion_pkg.source_pose_metrics import file_sha256, load_verified_source_pose_reference
    from exercise_motion_pkg import body_support_observation as bso
    from exercise_motion_pkg import foot_contact_observation as fco
    from exercise_motion_pkg.source_frame_clock import (
        load_verified_source_frame_clock, source_frame_clock_path_for_video,
        verified_review_frame_rows,
    )
    from exercise_motion_pkg.support_evidence import reviewed_source_support_veto

    requirements = contract.get("bodySupportRequirements") or {}
    if (contract.get("groundContactMode") not in {"continuous", "intermittent"}
            or (requirements.get("required") and not fit_only) or requirements.get("prohibited")
            or not contract.get("exerciseName")
            or reviewed_source_support_veto(evidence, video) is not None):
        return None

    def same_time(left, right):
        return math.isclose(float(left), float(right), abs_tol=1e-6, rel_tol=0.)

    try:
        clearance = source_selection_clearance_for_workspace(
            workspace, required=True, expected_exercise_name=contract["exerciseName"],
            expected_contract=contract,
        )
        video_sha = file_sha256(video)
        if (clearance.get("status") != "cleared"
                or clearance.get("selectedSegmentSha256") != video_sha
                or Path(clearance["selectedSegmentPath"]).resolve() != video.resolve()
                or not clearance.get("exerciseMotionContractSha256")
                or not clearance.get("sourceManifestSha256")
                or evidence.get("sourceVideoSha256") != video_sha
                or evidence.get("sourcePoseSupportEvidencePolicyVersion")
                != SOURCE_POSE_SUPPORT_EVIDENCE_POLICY_VERSION
                or evidence.get("sourcePoseSupportContractFingerprint")
                != source_pose_support_contract_fingerprint(contract)):
            return None
        manifest_bytes = Path(clearance["sourceManifestPath"]).read_bytes()
        manifest = loads_reconstruction_metadata(manifest_bytes)
        if (hashlib.sha256(manifest_bytes).hexdigest() != clearance["sourceManifestSha256"]
                or not isinstance(manifest, dict)
                or manifest.get("exerciseMotionContract") != contract):
            return None
        path, digest = _pose_reference_receipt_from_workspace(workspace)
        approved_phase = manifest.get("exactSourcePhaseValidation") or {}
        if (path is None or digest != file_sha256(path)
                or digest != approved_phase.get("sourcePoseReferenceSha256")):
            return None
        pose = load_verified_source_pose_reference(path, video)
        if not pose or (pose.get("sourcePoseEvidenceAudit") or {}).get("unresolved") is not False:
            return None
        patch = evidence.get("footPatchEvidence") or {}
        if (patch.get("available") is not True
                or patch.get("source") != "mediapipe_full_heel_forefoot"
                or patch.get("sourceVideoSha256") != video_sha
                or fco.foot_patch_source_pose_identity_failure(patch, pose)):
            return None
        clock_path = source_frame_clock_path_for_video(video)
        clock = load_verified_source_frame_clock(clock_path, expected_video_path=video)
        if clock.get("sourceVideoSha256") != clearance.get("sourceCutOriginalVideoSha256"):
            return None
        pending_support = None
        if requirements.get("required"):
            status = body_support_contract_evidence_status(
                contract, evidence, source_pose=pose, selected_video_path=video,
            )
            pending_support = status.get("pendingInferenceRequirements")
            if (not pending_support or status.get("status") != "insufficient_evidence"):
                return None
            if clearance.get("authority") == "connected_exact_cut_review":
                connected = manifest["connectedExactCutReview"]
                original_cut = Path(manifest["detectionSourceVideoPath"])
                original_clock = load_verified_source_frame_clock(
                    source_frame_clock_path_for_video(original_cut), expected_video_path=original_cut,
                )
                stage = _read_connected_pinned_json(connected["pendingSupport"])
                if (not clock.get("exactOrdinalInterval")
                        or original_clock["exactOrdinalInterval"] != clock["exactOrdinalInterval"]
                        or original_clock["frames"] != clock["frames"]
                        or "footReconstructionHypotheses" in stage
                        or stage.get("contradiction") is not False
                        or stage.get("evidence") != evidence
                        or not _reconstruction_only_pending_support_is_valid(
                            stage, selected_video=original_cut, source_pose_reference_path=path,
                            contract=contract,
                        )
                        or status != stage.get("contractStatus")
                        or stage.get("pendingInferenceRequirements") != pending_support
                        or any(item["requirement"]["region"] == "foot" for item in pending_support)):
                    return None
            elif clearance.get("authority") != "exact_pose_confirmation" or not fit_only:
                return None
        count = clock["outputFrameCount"]
        rows = verified_review_frame_rows(
            clock, expected_video_path=video, frame_ordinals=list(range(count)),
        )
        regional_review = evidence.get("connectedRegionalFootReview")
        regional = None
        if regional_review is not None:
            regional = _connected_forefoot_prior(regional_review, clearance, rows)
            if regional is None or evidence.get("contacts") or evidence.get("supportContacts"):
                return None
        times = patch["sourceTimesSec"]
        if (count < 2 or patch["sourceFrameCount"] != count or len(times) != count
                or any(not same_time(time - times[0], row["outputPtsSec"] - rows[0]["outputPtsSec"])
                       for time, row in zip(times, rows))):
            return None
        previous = -1
        pose_frames = pose["frames"]
        if any("sourceFrameOrdinal" not in frame for frame in pose_frames):
            # Keep the original pose for foot-patch identity; bind a copy to
            # the verified clock for ordinal checks without rewriting evidence.
            import copy
            binding = bind_cached_pose_association_to_verified_clock(
                source_pose_payload=copy.deepcopy(pose), source_video_path=video,
                source_video_sha256=video_sha,
            )
            if (binding is None or binding[1] != rows[0]["clockSha256"]
                    or (binding[0].get("sourcePoseEvidenceAudit") or {}).get("unresolved") is not False):
                return None
            pose_frames = binding[0]["frames"]
        for frame in pose_frames:
            ordinal = frame["sourceFrameOrdinal"]
            if (type(ordinal) is not int or not previous < ordinal < count
                    or frame["sourceVideoSha256"] != video_sha
                    or frame["sourceParentFrameIndex"] != rows[ordinal]["parentFrameIndex"]
                    or not same_time(frame["sourceTimeSec"], times[ordinal])
                    or not same_time(frame["sourcePtsTimeSec"], rows[ordinal]["outputPtsSec"])
                    or not same_time(frame["sourcePtsTicks"] * frame["sourcePtsTimeBaseSec"], rows[ordinal]["outputPtsSec"])):
                return None
            previous = ordinal

        observation = evidence.get("bodySupportObservation")
        timeline = []
        if observation is None:
            observation_status = "missing"
        elif isinstance(observation, dict):
            raw_timeline = observation.get("contactTimeline")
            unavailable_timeline = (
                isinstance(raw_timeline, dict)
                and raw_timeline.get("schemaVersion") == 1
                and raw_timeline.get("policyVersion") == bso.CONTACT_TIMELINE_POLICY_VERSION
                and raw_timeline.get("source") == "exact_source_visual_contact_timeline"
                and raw_timeline.get("sourceClock") == "video_frame_zero_seconds"
                and raw_timeline.get("status") == "unknown"
                and raw_timeline.get("reason") == "support_timeline_observer_unavailable"
                and raw_timeline.get("sourceVideoSha256") == video_sha
                and raw_timeline.get("samples") == []
            )
            if (observation.get("status") == "unknown"
                    and observation.get("reason") == "support_observer_unavailable"
                    and set(observation) <= {"status", "reason", "contactTimeline"}
                    and (raw_timeline is None or unavailable_timeline)):
                observation_status = "missing"
            else:
                answer = bso.validated_body_support_answer(observation)
                if (answer is None or observation.get("sourceVideoSha256") != video_sha
                        or any(answer.get(f"{side}FootSurface") not in {None, "unknown", "ground", "floor"}
                               for side in ("left", "right"))):
                    return None
                observation_status = "observed"
                if raw_timeline is not None and not unavailable_timeline:
                    timeline = bso.validated_body_support_contact_timeline(
                        observation, expected_video_sha256=video_sha,
                    )
                    if timeline is None:
                        return None
        else:
            return None

        visible = {}
        for sample in timeline:
            if not sample["visible"]:
                continue
            if (sample.get("contactRegion") == "foot"
                    and sample.get("rawContactSurface") == "raised_surface"):
                return None
            if sample.get("landmark", "foot") != "foot":
                continue
            side, index = sample["side"], sample["sourceFrameIndex"]
            state = sample["contactState"]
            if (side not in {"left", "right"} or not 0 <= index < count
                    or not same_time(sample["sourceTimeSec"], times[index])
                    or sample["surface"] not in {"unknown", "ground", "floor", "none"}):
                return None
            if state == "unknown":
                continue
            pose_match = fco._source_pose_frame_at_time(pose, times[index])
            if pose_match is None or sample["sourcePoseFrameIndex"] != pose_match["frameIndex"]:
                return None
            key = (side, index)
            if key in visible and visible[key] != state:
                return None
            visible[key] = state
        if regional and any(visible.get((regional[0], frame)) in {"full_sole", "heel_only"}
                            for frame in regional_review["heelClearanceFrames"]):
            return None

        def exposure(index):
            return {key: rows[index][key] for key in (
                "outputFrameOrdinal", "outputPtsSec", "parentFrameIndex", "parentTimeSec",
            )}

        feet = {}
        for side in ("left", "right"):
            rays = patch["feet"][side]["rayObservations"]
            if len(rays) < 2 and (regional is None or side == regional[0]):
                return None
            identity = {ray["sourceFrameIndex"]: ray["referenceFrameIndex"] for ray in rays}
            authorized = (set(range(regional[1], regional[2] + 1))
                          if regional and side == regional[0] else set())
            if regional and side == regional[0] and len(authorized & identity.keys()) < 2:
                return None
            states = [
                "visible_airborne" if visible.get((side, index)) in {"airborne", "no_contact"}
                else "support_prior_excluded" if regional and
                patch["feet"][side]["states"][index] in {"airborne", "no_contact"}
                else "inferred_forefoot" if index in authorized and index in identity
                else "identity_unresolved" if regional and side != regional[0]
                else "stance_unresolved" if index in identity else "identity_unresolved"
                for index in range(count)
            ]
            windows = []
            for state, group in groupby(range(count), key=states.__getitem__):
                indexes = list(group)
                windows.append({"hypothesis": state, "firstExposure": exposure(indexes[0]),
                                "lastExposure": exposure(indexes[-1])})
            feet[side] = {
                "identityBasis": "estimated_ankle_association" if len(rays) >= 2 else "unresolved",
                "identitySamples": [
                    {"exposure": exposure(index), "poseSampleIndex": identity[index]}
                    for index in sorted(identity)
                ],
                "windows": windows,
            }
        return {
            "schemaVersion": 1, "reconstructionOnly": True, "acceptanceEligible": False,
            "sourceApproval": False, "geometryApproval": False,
            "sourceVideoSha256": video_sha, "sourcePoseReferenceSha256": digest,
            "sourceManifestSha256": clearance["sourceManifestSha256"],
            "exerciseMotionContractSha256": clearance["exerciseMotionContractSha256"],
            "clockSha256": rows[0]["clockSha256"],
            "selectedClockReceiptSha256": file_sha256(clock_path),
            "parentVideoSha256": rows[0]["parentVideoSha256"],
            "optionalSupportObservation": observation_status, "feet": feet,
            **({"independentPendingSupport": pending_support} if pending_support else {}),
            **({"connectedRegionalFootReview": regional_review} if regional else {}),
        }
    except (OSError, KeyError, TypeError, ValueError, IndexError, OverflowError):
        return None


def validated_foot_reconstruction_hypotheses(
    stage: dict[str, Any], workspace: Path, video: Path, contract: dict[str, Any],
) -> dict[str, Any] | None:
    """Consume only a plan reproduced from current source authority."""
    plan = stage.get("footReconstructionHypotheses")
    if (not isinstance(plan, dict)
            or stage.get("reconstructionOnlyPendingInference") is not True
            or stage.get("contradiction") is not False
            or stage.get("timelineError") is not None
            or (stage.get("contractStatus") or {}).get("status") != "not_required"
            or (stage.get("readiness") or {}).get("passed") is not False):
        return None
    expected = source_foot_reconstruction_hypotheses(
        workspace, video, contract, stage.get("evidence") or {},
    )
    return expected if plan == expected else None


def _stage_result(
    *,
    evidence: dict[str, Any],
    readiness: dict[str, Any],
    contract_status: dict[str, Any],
    refreshed: bool,
    persisted: bool,
    steps: list[str],
    contradiction: bool = False,
    contract_insufficient: bool = False,
    timeline_status: str | None = None,
    timeline_error: BaseException | None = None,
    unresolved_ground_review: bool = False,
    stationary_sole_review_attempted: bool = False,
    reconstruction_only_pending_inference: bool = False,
    pending_inference_requirements: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "policyVersion": SOURCE_SUPPORT_STAGE_POLICY_VERSION,
        "evidence": evidence,
        "readiness": readiness,
        "contractStatus": contract_status,
        "refreshed": refreshed,
        "persisted": persisted,
        "steps": list(steps),
        "contradiction": contradiction,
        "contractInsufficient": contract_insufficient,
        "timelineStatus": timeline_status,
        "timelineError": timeline_error,
        "unresolvedGroundReview": unresolved_ground_review,
        "stationarySoleReviewAttempted": stationary_sole_review_attempted,
        "reconstructionOnlyPendingInference": reconstruction_only_pending_inference,
        "pendingInferenceRequirements": list(pending_inference_requirements or []),
    }


def pending_unobserved_foot_evidence(evidence: dict[str, Any]) -> dict[str, Any] | None:
    """Keep landmark evidence, but do not pass pose-only ankle candidates as contacts."""
    from exercise_motion_pkg.support_contacts import contact_is_inferred_source_pose_anchor

    for key in ("contacts", "supportContacts"):
        if any(
            not isinstance(row, dict)
            or not contact_is_inferred_source_pose_anchor(row)
            or row.get("supportKind") != "foot"
            or row.get("contactMotion") != "stationary"
            or row.get("anchorKind", "ankle") != "ankle"
            or row.get("jointName") not in {"left_ankle", "right_ankle"}
            for row in evidence.get(key) or []
        ):
            return None
    if "connectedRegionalFootReview" in evidence:
        return None
    return {**evidence, **{key: [] for key in ("contacts", "supportContacts") if key in evidence}}


SUPPORT_REVIEW_STATS: dict[str, int] = {}


def _count(name: str) -> None:
    SUPPORT_REVIEW_STATS[name] = SUPPORT_REVIEW_STATS.get(name, 0) + 1


def finalize_foot_landmarks(selected_video: Path, *, contract: dict[str, Any], steps: list[str]) -> bool:
    """Restore or extract the selected cut's bound foot landmarks before any review mode is chosen.

    The observer picks a labeled review only when the cut's landmarks are already cached, so
    reviewing first silently downgraded sibling attempts to unlabeled images. Extraction is
    cached by exact video and model bytes. Returns False when landmarks are required but
    unavailable; callers must then treat them as a named missing dependency, not downgrade.
    """
    from exercise_motion_pkg import foot_contact_observation as fco

    if (contract or {}).get("groundContactMode") not in {"continuous", "intermittent"}:
        return True
    if fco.load_cached_foot_landmarks(Path(selected_video)) is not None:
        _count("landmarks_restored")
        return True
    try:
        landmarks = fco.observe_foot_landmarks(Path(selected_video))
    except (OSError, RuntimeError, ValueError):
        landmarks = None
    available = isinstance(landmarks, dict) and bool(landmarks.get("available", True))
    steps.append("foot_landmarks_extracted" if available else "foot_landmarks_unavailable")
    _count("landmarks_extracted" if available else "landmarks_unavailable")
    return available


def _reviewer_identity(bso: Any, caption_images: Callable[..., str] | None) -> Any:
    """The reviewer part of a request key; the observer re-validates its own review identity."""
    if caption_images is None:
        return None
    try:
        return bso._review_model_identity(caption_images)
    except (TypeError, AttributeError, ValueError):
        return repr(getattr(caption_images, "settings", None))


def observe_support_once(
    candidate_workspace: Path, selected_video: Path, caption_images: Callable[..., str] | None,
    *, contract: dict[str, Any] | None = None, **observer_kwargs: Any,
) -> dict[str, Any]:
    """One body-support review per distinct evidence request, shared by every attempt.

    The request key covers the exact cut, its bound landmarks, label mode, sampled-field
    request, contract, reviewer/model and policy; attempt keys are provenance only. The
    observer still validates every cached receipt against its own identity checks. A claim
    is held only around the model call, so waiting aliases hold no GPU capacity and then
    find the owner's receipt. Attempt-local receipts are seeded in and mirrored back.
    """
    from exercise_motion_pkg import body_support_observation as bso
    from exercise_motion_pkg.source_work_receipts import digest_json, stage_claim

    selected_video = Path(selected_video)
    attempt_dir = Path(candidate_workspace) / "segment_detection" / "body_support"
    try:
        digest = hashlib.sha256(selected_video.read_bytes()).hexdigest()
    except OSError:  # no readable cut: the observer owns that failure unchanged
        return bso.observe_body_support(selected_video, caption_images, attempt_dir, **observer_kwargs)
    landmarks = bso._support_identity_landmarks(selected_video, digest)
    request = {
        "cut": digest,
        "landmarks": digest_json(landmarks) if landmarks is not None else None,
        "labeled": bool(observer_kwargs.get("require_labeled_identity")),
        "knee": bool(observer_kwargs.get("require_knee_observation")),
        "fields": sorted(observer_kwargs.get("required_observation_fields") or ()),
        "request": observer_kwargs.get("request_identity"),
        "contract": digest_json(contract or {}),
        "reviewer": _reviewer_identity(bso, caption_images),
        "policy": bso.POLICY_VERSION,
    }
    key = digest_json(request)
    root = Path(candidate_workspace).parent / "source-review-cache"
    shared = root / "body-support" / key[:40]
    shared.mkdir(parents=True, exist_ok=True)
    if attempt_dir.is_dir():
        for path in attempt_dir.glob(f"body-support-{digest}*.json"):
            if not (shared / path.name).exists():
                shutil.copy2(path, shared / path.name)

    def run() -> dict[str, Any]:
        return bso.observe_body_support(selected_video, caption_images, shared, **observer_kwargs)

    if caption_images is None:
        result = run()
    else:
        with stage_claim(root / "stage-claims", f"support-{key[:40]}"):
            before = {p.name for p in shared.glob("*.json")}
            result = run()
            _count("review_requests_cache_hit" if before == {p.name for p in shared.glob("*.json")}
                   else "review_requests_model_call")
    attempt_dir.mkdir(parents=True, exist_ok=True)
    for path in shared.glob(f"body-support-{digest}*.json"):
        target = attempt_dir / path.name
        if not target.exists() or target.read_bytes() != path.read_bytes():
            shutil.copy2(path, target)
    return result


def _answer_supplies_missing_stance_calibration(evidence: dict[str, Any], answer: dict[str, Any]) -> bool:
    """True when a newly validated answer names a stance the foot patch lacked to calibrate.

    Only an observed stationary ground/raised-surface label counts; an ``unknown`` side stays
    unknown and is never promoted by this check.
    """
    feet = (evidence.get("footPatchEvidence") or {}).get("feet") or {}
    return any(
        (feet.get(side) or {}).get("reason") == "no_observed_stance_calibration"
        and answer.get(f"{side}Foot") in {"stationary_full_sole", "stationary_forefoot"}
        and answer.get(f"{side}FootSurface") in {"ground", "raised_surface"}
        for side in ("left", "right"))


def _deduplicate_endpoint_timeline(evidence: dict[str, Any]) -> dict[str, Any]:
    """A cached body review can include the timeline built after the first endpoint review."""
    endpoint = evidence.get("sourceFootEndpointObservation")
    body = evidence.get("bodySupportObservation")
    if (not isinstance(endpoint, dict) or not isinstance(body, dict)
            or "contactTimeline" not in body or endpoint.get("contactTimeline") != body["contactTimeline"]):
        return evidence
    review = dict(endpoint)
    review.pop("contactTimeline", None)
    return {**evidence, "sourceFootEndpointObservation": review}


def ensure_foot_endpoint_review(
    candidate_workspace: Path, selected_video: Path, *, contract: dict[str, Any],
    caption_images: Callable[..., str] | None, evidence: dict[str, Any], source_digest: str,
    steps: list[str], landmarks_ready: bool = True,
) -> dict[str, Any]:
    """Obtain the endpoint-visibility review the foot patch requires, once per exact cut.

    The patch producer demands a reviewed ``footEndpointEvidence`` (policy v1) before ray
    constraints may be used, but a ``not_required`` contract never reached an observer, so
    the review was absent and later reported as a video mismatch. Valid cached reviews are
    reused by the observer; otherwise one exact-cut, labeled-identity review is requested.
    The result is kept under ``sourceFootEndpointObservation`` so no contact claim is
    imported into body-support gates; an inconclusive review stays insufficient and the
    existing readiness/pending routes decide. Unavailable evidence is never contact.
    """
    from exercise_motion_pkg import body_support_observation as bso
    from exercise_motion_pkg.source_observability import source_foot_endpoint_readiness

    if contract.get("groundContactMode") not in {"continuous", "intermittent"}:
        return evidence
    evidence = _deduplicate_endpoint_timeline(evidence)
    readiness = source_foot_endpoint_readiness(evidence)
    if not readiness.get("required") or readiness.get("passed"):
        return evidence
    current = evidence.get("sourceFootEndpointObservation", evidence.get("bodySupportObservation"))
    if (isinstance(current, dict) and current.get("footEndpointEvidence")
            and str(current.get("sourceVideoSha256") or "").casefold() == source_digest.casefold()
            and bso.support_review_presentation_is_current(current, selected_video)):
        return evidence  # a review of this exact cut exists; it is simply inconclusive
    if not landmarks_ready:
        steps.append("foot_endpoint_review_blocked_missing_landmarks")
        return evidence  # a named dependency: never downgrade to an unlabeled review
    observation = observe_support_once(
        candidate_workspace, selected_video, caption_images, contract=contract,
        existing_observation=evidence.get("bodySupportObservation"),
        require_labeled_identity=True,
    )
    if (not isinstance(observation, dict)
            or str(observation.get("sourceVideoSha256") or "").casefold() != source_digest.casefold()):
        steps.append("foot_endpoint_review_unavailable")
        return evidence
    steps.append("foot_endpoint_review")
    return _deduplicate_endpoint_timeline({**evidence, "sourceFootEndpointObservation": observation})


def produce_pending_foot_reconstruction_stage(
    workspace: Path, video: Path, contract: dict[str, Any], evidence: dict[str, Any],
    source_pose: dict[str, Any] | None, *, source_pose_reference: dict[str, Any] | None,
    contract_status: dict[str, Any], steps: list[str], refreshed: bool = False,
    persisted: bool = False, timeline_status: str | None = None,
    stationary_sole_review_attempted: bool = False,
) -> dict[str, Any] | None:
    """Derive a transient plan from reconciled evidence; never consult an observer itself."""
    from exercise_motion_pkg.support_evidence import pre_reconstruction_source_support_readiness

    ground_contact_mode = contract.get("groundContactMode")
    if (contract_status.get("status") != "not_required"
            or ground_contact_mode not in {"continuous", "intermittent"}):
        return None
    readiness = pre_reconstruction_source_support_readiness(
        evidence, source_frames=(source_pose or {}).get("frames"),
        ground_contact_mode=ground_contact_mode, source_pose=source_pose_reference,
        source_video_path=video, exercise_motion_contract=contract,
    )
    reasons = set(readiness.get("rejectionReasons") or [])
    if readiness.get("passed") or not reasons or reasons - {
        "source_support_observation_invalid",
        "physical_endpoint_visibility_unresolved",
        "source_support_contact_evidence_incomplete",
        "stationary_contact_evidence_unavailable",
        "toe_only_without_scene_registration",
    }:
        return None
    hypotheses = source_foot_reconstruction_hypotheses(workspace, video, contract, evidence)
    if hypotheses is None:
        return None
    if hypotheses["optionalSupportObservation"] == "missing":
        readiness = {**readiness, "rejectionReasons": [
            "optional_source_support_observation_missing"
            if reason == "source_support_observation_invalid" else reason
            for reason in readiness["rejectionReasons"]
        ]}
    return {
        **_stage_result(
            evidence=evidence, readiness=readiness, contract_status=contract_status,
            refreshed=refreshed, persisted=persisted, timeline_status=timeline_status,
            stationary_sole_review_attempted=stationary_sole_review_attempted,
            steps=[*steps, "foot_movement_hypotheses_reconstruction_only"],
            reconstruction_only_pending_inference=True,
        ),
        "footReconstructionHypotheses": hypotheses,
    }


_DISPOSITION_CODE_MODULES = (
    "support_answers.py", "support_stationarity.py", "support_contacts.py", "contact_exposures.py",
    "support_masks.py", "support_evidence.py", "surface_binding.py",
    "source_support_stage.py", "source_observability.py", "support_geometry.py",
    "body_support_observation.py", "foot_contact_observation.py", "source_support_tracking.py",
    "inferred_foot_support.py", "sole_transition.py", "regional_foot_contact.py", "contact_constraints.py",
)
_TRANSIENT_STEPS = frozenset({
    "feco_unavailable",
    "foot_landmarks_unavailable", "foot_endpoint_review_unavailable",
    "foot_endpoint_review_blocked_missing_landmarks",
})
_TRANSIENT_REASONS = frozenset({
    "source_support_observation_invalid", "source_support_evidence_persistence_unavailable",
})


def support_dependency_fingerprint(
    candidate_workspace: Path, selected_video: Path, contract: dict[str, Any] | None,
) -> tuple[str, str]:
    """``(cut key, fingerprint)``: the cut's bytes and every dependency its support judgement uses.

    New evidence (a reviewed receipt, landmarks), a new capability (stage or observer code),
    policy or contract changes alter the fingerprint and reopen the cut. Aliases, timestamps
    and retry counters are not part of it.
    """
    from exercise_motion_pkg.source_work_receipts import digest_json, sha256_file

    selected_video = Path(selected_video)
    cut = sha256_file(selected_video)
    root = Path(candidate_workspace).parent / "source-review-cache" / "body-support"
    receipts = sorted(
        (path.name, sha256_file(path))
        for path in root.glob(f"*/body-support-{cut}*.json")) if root.is_dir() else []
    landmark_dir = selected_video.parent / "foot_landmarks"
    landmarks = sorted(
        (path.name, sha256_file(path))
        for path in landmark_dir.glob(f"{cut}*.json")) if landmark_dir.is_dir() else []
    package = Path(__file__).resolve().parents[1]
    code = {}
    modules = _DISPOSITION_CODE_MODULES
    if feco_home():
        modules += ("feco_review.py", "feco_inference.py")
    from exercise_motion_pkg.contracts.source_paths import expanded_names

    for name in expanded_names(modules):
        try:
            code[name] = sha256_file(package / name)
        except OSError:
            code[name] = None
    return cut, digest_json({
        "cut": cut, "contract": digest_json(contract or {}), "receipts": receipts,
        "landmarks": landmarks, "code": code, "stagePolicy": SOURCE_SUPPORT_STAGE_POLICY_VERSION,
    })


def _stage_is_exhausted(result: dict[str, Any]) -> tuple[bool, list[str]]:
    """Whether unresolved support is a stable outcome of this evidence, and its reasons."""
    if result.get("contradiction") or result.get("timelineError") is not None:
        return False, []
    if _TRANSIENT_STEPS.intersection(result.get("steps") or ()):
        return False, []
    readiness = result.get("readiness") or {}
    reasons = [str(item) for item in (readiness.get("rejectionReasons") or ())]
    if _TRANSIENT_REASONS.intersection(reasons):
        return False, []
    unresolved = bool(result.get("contractInsufficient")) or (
        bool(readiness) and not readiness.get("passed"))
    if not unresolved or result.get("reconstructionOnlyPendingInference"):
        return False, []
    return True, reasons or [
        str(item) for item in ((result.get("contractStatus") or {}).get("failures") or ())]


def observe_source_support_stage(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Run the support chain once, recording stable unresolved outcomes as cut dispositions.

    The chain itself reuses every completed review/landmark receipt, so a repeated call is
    cheap; the disposition tells schedulers that this exact evidence is exhausted so they
    advance to distinct cuts instead of re-queueing aliases. ``cutDisposition.reused`` is
    true only when an identical, previously recorded disposition still matches before the
    chain ran. Transient failures are never recorded; changed evidence reopens the cut.
    """
    from exercise_motion_pkg.source_work_receipts import read_disposition, write_disposition

    parameters = ("candidate_workspace", "selected_video")
    bound = {name: value for name, value in zip(parameters, args)}
    bound.update({name: kwargs[name] for name in parameters if name in kwargs})
    workspace, video = Path(bound["candidate_workspace"]), Path(bound["selected_video"])
    contract = kwargs.get("contract")
    root = workspace.parent / "source-review-cache" / "cut-dispositions"
    try:
        cut, before = support_dependency_fingerprint(workspace, video, contract)
        prior = read_disposition(root, cut, fingerprint=before)
    except OSError:
        return _observe_source_support_stage_impl(*args, **kwargs)
    result = _observe_source_support_stage_impl(*args, **kwargs)
    if result.get("reconstructionOnlyPendingInference") and prior is not None \
            and prior.get("status") == "pending_inference_terminal":
        # This exact cut and every dependency (evidence, policies, inference code) already ended
        # pending without a publishable path; reconstructing it again cannot change that.
        _count("dispositions_reused")
        return {**result, "cutDisposition": {
            "status": "pending_inference_terminal", "reused": True, "cutKey": cut,
            "reasons": list((prior.get("detail") or {}).get("reasons") or [])}}
    exhausted, reasons = _stage_is_exhausted(result)
    if not exhausted:
        return result
    try:
        _, after = support_dependency_fingerprint(workspace, video, contract)
        if prior is None or after != before:
            write_disposition(
                root, cut, status="evidence_exhausted", reason=",".join(reasons) or "unresolved",
                fingerprint=after, detail={"reasons": reasons})
    except OSError:
        return result
    reused = prior is not None and prior.get("status") == "evidence_exhausted" and after == before
    _count("dispositions_reused" if reused else "dispositions_recorded")
    return {**result, "cutDisposition": {
        "status": "evidence_exhausted", "reasons": reasons, "reused": reused, "cutKey": cut}}


def _observe_source_support_stage_impl(
    candidate_workspace: Path,
    selected_video: Path,
    *,
    contract: dict[str, Any] | None,
    caption_images: Callable[..., str] | None,
    source_pose: dict[str, Any] | None,
    source_pose_reference: dict[str, Any] | None,
    source_foot_support_evidence: dict[str, Any] | None,
    contract_status_fn: Callable[..., dict[str, Any]],
    stance_review_cache_dir: Path | None = None,
    joint_names: Sequence[str] | None = None,
    persist_evidence: bool = True,
    persist_fn: Callable[[Path, str, dict[str, Any]], bool] | None = None,
    write_json_fn: Callable[[Path, dict[str, Any]], None] | None = None,
    write_repair_marker: bool = True,
    force_observation: bool = False,
    observed_body_surface_supports: Sequence[dict[str, Any]] | None = None,
    prior_timeline_request_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the bounded exact-cut support observation/readiness chain once.

    ``contract_status_fn`` must be ``body_support_contract_evidence_status``
    (passed by the caller to avoid a module import cycle).  The returned
    evidence is in-memory and already persisted when ``persist_evidence`` is
    true and exact-cut receipts are available.
    """
    from exercise_motion_pkg import body_support_observation as bso
    from exercise_motion_pkg import foot_contact_observation as fco
    from exercise_motion_pkg.support_evidence import pre_reconstruction_source_support_readiness
    from exercise_motion_pkg.smpl_joint_names import SMPL_JOINT_NAMES

    persist_fn = persist_fn or persist_exact_source_support_evidence
    write_json_fn = write_json_fn or write_json_atomic
    candidate_workspace = Path(candidate_workspace)
    selected_video = Path(selected_video)
    contract = contract if isinstance(contract, dict) else {}
    ground_contact_mode = contract.get("groundContactMode")
    requirements = contract.get("bodySupportRequirements")
    contract_requires_observation = isinstance(requirements, dict) and bool(
        requirements.get("required") or requirements.get("prohibited")
    )
    discovery_hints = bso.body_support_discovery_hint_items(contract)
    # A typed requirement or an explicit caller request owns source
    # observation. Ground mode is judged by readiness itself, so it must not
    # silently turn a wave candidate with no retained evidence into a new
    # observation after this refactor; the legacy owner opts in with
    # ``force_observation``.
    observation_required = bool(
        force_observation or contract_requires_observation or discovery_hints
    )
    joint_names = list(joint_names or SMPL_JOINT_NAMES)
    steps: list[str] = []
    refreshed = False
    persisted = False
    evidence = (
        dict(source_foot_support_evidence)
        if isinstance(source_foot_support_evidence, dict)
        else {}
    )
    review_step = _attach_selected_negative_support_review(candidate_workspace, evidence)
    if review_step:
        steps.append(review_step)
    if (not isinstance(source_foot_support_evidence, dict) and not observation_required
            and "reviewedNegativeSupport" not in evidence):
        # No source observation is owned or requested. Preserve the legacy
        # behavior of proceeding without inventing support evidence.
        contract_status = contract_status_fn(
            contract, evidence, source_pose=source_pose,
            selected_video_path=selected_video,
        )
        return _stage_result(
            evidence=evidence,
            readiness={
                "status": "not_observed",
                "required": False,
                "available": False,
                "evaluated": False,
                "passed": True,
                "rejectionReasons": [],
            },
            contract_status=contract_status,
            refreshed=False,
            persisted=False,
            steps=["observation_not_required"],
        )

    source_digest = hashlib.sha256(selected_video.read_bytes()).hexdigest()
    if "reviewedNegativeSupport" in evidence:
        reviewed_readiness = pre_reconstruction_source_support_readiness(
            evidence, source_frames=(source_pose or {}).get("frames"),
            ground_contact_mode=ground_contact_mode, source_pose=source_pose_reference,
            source_video_path=selected_video, exercise_motion_contract=contract,
        )
        veto = reviewed_readiness.get("reviewedNegativeSupportVeto")
        # A verified negative must survive a fresh process even when it causes
        # an early return. Never commit an unreadable or misbound selection.
        if (review_step == "selected_negative_support_review_attached"
                and (veto or {}).get("reason") != "native_floor_review_unverified"):
            refreshed = True
            if veto and persist_evidence:
                persisted = persist_fn(candidate_workspace, source_digest, evidence)
        if veto:
            return _stage_result(
                evidence=evidence, readiness=reviewed_readiness,
                contract_status=contract_status_fn(
                    contract, evidence, source_pose=source_pose,
                    selected_video_path=selected_video,
                ),
                refreshed=refreshed, persisted=persisted,
                steps=[*steps, "reviewed_negative_support_veto"],
            )
    body_support_dir = candidate_workspace / "segment_detection" / "body_support"
    stance_cache_dir = (
        Path(stance_review_cache_dir)
        if stance_review_cache_dir is not None
        else candidate_workspace / "source-review-cache" / "stance-intervals"
    )
    if not evidence and observation_required:
        evidence = {"contacts": []}
    if evidence:
        cached_digest = evidence.get("sourceVideoSha256")
        if ((cached_digest
             and str(cached_digest).casefold() != source_digest.casefold())
                or (observation_required and not cached_digest)):
            # Never carry support claims from a different cut into this
            # candidate's source decision.
            evidence = {"sourceVideoSha256": source_digest, "contacts": []}
            refreshed = True
            steps.append("source_identity_reset")

    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose,
        selected_video_path=selected_video,
    )
    landmarks_ready = finalize_foot_landmarks(selected_video, contract=contract, steps=steps)
    evidence = ensure_foot_endpoint_review(
        candidate_workspace, selected_video, contract=contract, caption_images=caption_images,
        evidence=evidence, source_digest=source_digest, steps=steps,
        landmarks_ready=landmarks_ready,
    )
    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose, selected_video_path=selected_video,
    )
    existing_observation = evidence.get("bodySupportObservation")
    prior_answer = bso.validated_body_support_answer(existing_observation)
    if (contract_status.get("status") != "contradicted"
            and (bso.source_support_observation_needed(
                source_pose, evidence, contract)
                 or isinstance(existing_observation, dict))):
        required_observation_fields = bso.body_support_discovery_observation_fields(
            contract)
        request_identity = bso.body_support_discovery_request_identity(contract)
        reused_reviewed_coarse = False
        if isinstance(existing_observation, dict):
            # First ask the normal observer's cache-only path. It validates the
            # exact video, policy, discovery request and required fields while
            # preserving the original reviewIdentity. A new provider identity
            # must not cause a second coarse review of unchanged, complete
            # source evidence; the provider is still used below for any new
            # timeline observations.
            cached_observation = observe_support_once(
                candidate_workspace, selected_video, None,
                contract=contract,
                existing_observation=existing_observation,
                require_knee_observation=True,
                required_observation_fields=required_observation_fields,
                request_identity=request_identity,
            )
            cached_answer = bso.validated_body_support_answer(cached_observation)
            reused_reviewed_coarse = bool(
                isinstance(cached_observation, dict)
                and cached_observation.get("status") == "observed"
                and str(cached_observation.get("sourceVideoSha256") or "").casefold()
                == source_digest.casefold()
                and cached_observation.get("policyVersion") == bso.POLICY_VERSION
                and isinstance(cached_observation.get("reviewIdentity"), dict)
                and bool(cached_observation.get("reviewIdentity"))
                and (request_identity is None
                     or cached_observation.get("requestIdentity") == request_identity)
                and cached_answer is not None
                and bso.body_support_observation_covers(
                    cached_observation, required_observation_fields,
                )
            )
            if reused_reviewed_coarse:
                existing_observation = cached_observation
                steps.append("coarse_support_cache_reused")
            elif caption_images is None:
                # Keep cache-only callers fail-closed when a receipt is stale,
                # incomplete or unbound; no model is available to repair it.
                existing_observation = cached_observation
        if not reused_reviewed_coarse and caption_images is not None:
            # Invalid/missing cache uses the current provider and its actual
            # identity through the normal owner.
            existing_observation = observe_support_once(
                candidate_workspace, selected_video, caption_images,
                contract=contract,
                existing_observation=existing_observation,
                require_knee_observation=True,
                required_observation_fields=required_observation_fields,
                request_identity=request_identity,
            )
            refreshed = True
        elif not reused_reviewed_coarse:
            # Cache-only validation produced the current observer-unavailable
            # result, which remains unresolved and is never promoted.
            refreshed = existing_observation != evidence.get("bodySupportObservation")
        if not reused_reviewed_coarse:
            steps.append("coarse_support_observation")
        evidence["bodySupportObservation"] = existing_observation
        evidence = _deduplicate_endpoint_timeline(evidence)

    new_answer = bso.validated_body_support_answer(existing_observation)
    # A retained answer may already be valid while its patch was classified
    # without that answer. Refresh before unknown spans trigger new reviews.
    if (source_pose is not None and new_answer is not None
            and ((prior_answer is None and evidence.get('sourcePoseDistalAnklePolicyVersion') == 1)
                 or (_answer_supplies_missing_stance_calibration(evidence, new_answer)
                     and (prior_answer is None or fco.foot_patch_requires_refresh(
                         evidence, None, source_pose=source_pose))))):
        # Pose requalification can split the ankle support before the visual
        # review exists. Reclassify from the same raw landmarks once that
        # independent review is available; do not restore the rejected ankle
        # lock merely to keep the forefoot's contact candidate alive.
        landmarks = fco.load_cached_foot_landmarks(selected_video)
        if landmarks is not None:
            evidence = fco.add_observed_foot_contacts(evidence, landmarks, source_pose,
                                                      source_video_path=selected_video)
            refreshed = True
            steps.append('distal_ankle_review_patch_refresh')

    # A previously persisted dense review must also refresh its derived
    # contacts/material proof before this attempt's first readiness check.
    dense_refresh = refresh_source_foot_contacts_from_dense_sole_review(
        evidence, selected_video, source_pose,
    )
    if dense_refresh is not None:
        evidence = dense_refresh
        refreshed = True
        steps.append("dense_sole_review_refresh")

    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose,
        selected_video_path=selected_video,
    )
    if (contract_status.get("status") == "contradicted"
            and not _unresolved_required_legacy_requirements(requirements, contract_status)):
        if refreshed and persist_evidence:
            persisted = persist_fn(candidate_workspace, source_digest, evidence)
        return _stage_result(
            evidence=evidence, readiness={}, contract_status=contract_status,
            refreshed=refreshed, persisted=persisted, steps=steps,
            contradiction=True,
        )

    def current_support_readiness() -> dict[str, Any]:
        bso.materialize_knee_support({
            "jointNames": joint_names,
            "sourceFootSupportEvidence": evidence,
        }, source_pose_reference)
        return pre_reconstruction_source_support_readiness(
            evidence,
            source_frames=(source_pose or {}).get("frames"),
            ground_contact_mode=ground_contact_mode,
            source_pose=source_pose_reference,
            source_video_path=selected_video,
            exercise_motion_contract=contract,
        )

    readiness = current_support_readiness()
    answer = bso.validated_body_support_answer(existing_observation)
    if (not readiness.get("passed")
            and (answer is None
                 or any(f"{side}Knee" not in answer for side in ("left", "right")))):
        existing_observation = observe_support_once(
            candidate_workspace, selected_video, caption_images,
            contract=contract,
            existing_observation=existing_observation,
            require_knee_observation=True,
            required_observation_fields=bso.body_support_discovery_observation_fields(
                contract),
            request_identity=bso.body_support_discovery_request_identity(contract),
        )
        evidence["bodySupportObservation"] = existing_observation
        evidence = _deduplicate_endpoint_timeline(evidence)
        refreshed = True
        steps.append("knee_support_observation")
        readiness = current_support_readiness()

    if (source_pose is not None
            and (not readiness.get("passed") or bool(evidence.get("footPatchEvidence")))):
        # The retained phase cache may have been classified with an older
        # foot-patch policy. Coarse readiness validates body support, not patch
        # policy/material freshness, so reclassify the exact selected cut
        # whenever the persisted patch is stale, independently of readiness.
        # This must happen before spending a GPU reconstruction attempt.
        from exercise_motion_pkg.source_support_tracking import FOOT_MATERIAL_POLICY_VERSION

        patch = evidence.get("footPatchEvidence") or {}
        if (patch.get("policyVersion") != fco.POLICY_VERSION
                or patch.get("materialStationarityPolicyVersion")
                != FOOT_MATERIAL_POLICY_VERSION):
            landmarks = fco.observe_foot_landmarks(selected_video)
            evidence = fco.add_observed_foot_contacts(
                evidence, landmarks, source_pose,
                source_video_path=selected_video,
            )
            refreshed = True
            steps.append("foot_patch_reclassification")
            readiness = current_support_readiness()

    timeline_status: str | None = None
    timeline_error: BaseException | None = None
    if (source_pose is not None
            and bso._contact_timeline_candidates(source_pose, evidence)):
        # The observer owns cache freshness; matching IDs alone cannot reuse
        # evidence from a different crop or reviewer. One bounded exact-cut
        # timeline can resolve patch ambiguity even when coarse readiness
        # passes. Persist its receipt before any later bake reloads the
        # retained source metrics.
        evidence_key = contact_timeline_repair_key(
            source_digest, source_pose_reference, evidence,
        )
        repair_marker_path = (
            candidate_workspace / "segment_detection"
            / "source_foot_contact_timeline_repair.json"
        )
        timeline_status = "observer_error"
        try:
            timeline = bso.observe_foot_contact_timeline(
                selected_video,
                source_pose_reference,
                evidence,
                caption_images,
                body_support_dir,
                **({"review_steps": steps} if feco_home() else {}),
                **({"prior_request_evidence": prior_timeline_request_evidence}
                   if prior_timeline_request_evidence is not None else {}),
            )
            if isinstance(timeline, dict):
                if not isinstance(existing_observation, dict):
                    existing_observation = {
                        "status": "unknown",
                        "reason": "coarse_support_observation_unavailable",
                        "sourceVideoSha256": source_digest,
                    }
                existing_observation = dict(existing_observation)
                existing_observation["contactTimeline"] = timeline
                if (caption_images is not None
                        and bso.timeline_needs_nonfoot_visibility_review(timeline)):
                    existing_observation["nonfootVisibilityReview"] = (
                        bso.observe_nonfoot_contact_visibility(
                            selected_video,
                            source_pose_reference,
                            {**evidence, "bodySupportObservation": existing_observation},
                            caption_images,
                            body_support_dir,
                            contact_timeline=timeline,
                        )
                    )
                from exercise_motion_pkg.regional_foot_contact import reconcile_regional_foot_contacts
                timeline = reconcile_regional_foot_contacts(
                    selected_video, source_pose_reference, existing_observation)
                existing_observation["contactTimeline"] = timeline
                evidence["bodySupportObservation"] = existing_observation
                evidence = _deduplicate_endpoint_timeline(evidence)
                refreshed = True
                timeline_status = str(timeline.get("status") or "unknown")
                evidence = reclassify_source_foot_contacts_from_timeline(
                    evidence, timeline, selected_video, source_pose,
                )
                # Admission judges the returned derivation, not whether its
                # receipt was written. Persistence failures remain gated below.
                readiness = current_support_readiness()
                if persist_evidence:
                    if persist_fn(candidate_workspace, source_digest, evidence):
                        persisted = True
                    else:
                        timeline_status = "persistence_unavailable"
                        readiness = _downgrade_for_persistence_failure(readiness)
        except Exception as exc:
            if is_storage_failure(exc):
                raise
            timeline_error = exc
        if write_repair_marker:
            marker = {
                "schemaVersion": 1,
                "policyVersion": bso.CONTACT_TIMELINE_POLICY_VERSION,
                "sourceVideoSha256": source_digest,
                "evidenceKey": evidence_key,
                "status": timeline_status,
                "attemptedAt": _utc_now(),
            }
            if timeline_error is not None:
                marker["errorType"] = type(timeline_error).__name__
                marker["error"] = str(timeline_error)[:1000]
            write_json_fn(repair_marker_path, marker)
        if timeline_error is not None:
            return _stage_result(
                evidence=evidence, readiness=readiness,
                contract_status=contract_status, refreshed=refreshed,
                persisted=persisted, steps=steps,
                timeline_status=timeline_status, timeline_error=timeline_error,
            )

    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose,
        selected_video_path=selected_video,
    )
    legacy_followup_requirements = _unresolved_required_legacy_requirements(
        requirements, contract_status,
    )
    legacy_contact_regions = {"ankle", "foot", "knee", "hand", "pelvis", "upper_back", "head"}
    surface_review_requests = _body_surface_review_requests(requirements, discovery_hints)
    generic_requested = any(
        isinstance(item, dict) and item.get("region") not in legacy_contact_regions
        for disposition in _BODY_SURFACE_REVIEW_DISPOSITIONS
        for item in surface_review_requests.get(disposition, [])
    ) or bool(legacy_followup_requirements)
    generic_reviews = _generic_body_surface_review_records(
        surface_review_requests, selected_video, source_pose_reference,
        include_legacy_requirements=legacy_followup_requirements,
    ) if generic_requested and isinstance(source_pose_reference, dict) else []
    pose_reference_path, pose_reference_sha256 = (
        _pose_reference_receipt_from_workspace(candidate_workspace)
        if generic_reviews else (None, None)
    )
    if generic_requested and not isinstance(source_pose_reference, dict):
        evidence["bodySurfaceContactEvidence"] = {
            "schemaVersion": 1, "sourceVideoSha256": source_digest,
            "status": "insufficient_evidence", "reason": "verified_source_pose_unavailable",
            "sourceApproval": False, "geometryApproval": False, "reviews": [],
        }
        refreshed = True
        steps.append("generic_body_surface_review_unresolved")
    if generic_reviews:
        from exercise_motion_pkg.body_surface_evidence import (
            review_body_surface_contact_samples,
            verify_body_surface_contact_evidence,
        )

        cached_bundle = evidence.get("bodySurfaceContactEvidence")
        cached_reviews = (cached_bundle.get("reviews")
                          if isinstance(cached_bundle, dict) else None)
        cached_by_id = {
            item.get("contactId"): item for item in cached_reviews or []
            if isinstance(item, dict)
        }
        review_identity = bso._review_model_identity(caption_images)
        review_rows = []
        unresolved = False
        discovery_unresolved = False
        for review_request in generic_reviews:
            template = review_request["record"]
            cached = cached_by_id.get(template["contactId"])
            reviewed = None
            cached_record = cached.get("record") if isinstance(cached, dict) else None
            template_rows = template["sourceEvidence"]["observations"]
            cached_source = (cached_record.get("sourceEvidence")
                             if isinstance(cached_record, dict) else None)
            cached_rows = cached_source.get("observations") if isinstance(cached_source, dict) else None
            cached_matches_request = bool(
                isinstance(cached, dict)
                and cached.get("requirement") == review_request["requirement"]
                and isinstance(cached_record, dict)
                and isinstance(cached_source, dict)
                and cached_record.get("contactId") == template.get("contactId")
                and cached_record.get("bodyRegion") == template.get("bodyRegion")
                and cached_record.get("contactMode") == template.get("contactMode")
                and all(cached_source.get(key) == template["sourceEvidence"].get(key)
                        for key in ("sourceVideoSha256", "sourcePosePayloadSha256",
                                    "sourceFrameClockReceiptSha256"))
                and isinstance(cached_rows, list) and len(cached_rows) == len(template_rows)
                and all(all(cached_row.get(key) == template_row.get(key) for key in (
                    "sampleId", "sourceTimeSec", "sourcePoseFrameIndex", "sourceFrameIndex",
                    "sourceFps", "surfaceId"))
                    for cached_row, template_row in zip(cached_rows, template_rows))
            )
            if (isinstance(cached, dict)
                    and cached_matches_request
                    and isinstance(cached.get("record"), dict)
                    and isinstance(cached.get("receiptPath"), str)
                    and isinstance(cached.get("receiptSha256"), str)):
                try:
                    verified = verify_body_surface_contact_evidence(
                        cached["record"], selected_video, source_pose_reference,
                        review_receipt_path=cached["receiptPath"],
                        review_receipt_sha256=cached["receiptSha256"],
                        source_pose_reference_path=pose_reference_path,
                        source_pose_reference_sha256=pose_reference_sha256,
                    )
                    receipt = json.loads(Path(cached["receiptPath"]).read_text(encoding="utf-8"))
                    if caption_images is None or receipt.get("reviewIdentity") == review_identity:
                        reviewed = {**cached, "verifiedEvidence": verified}
                except (OSError, ValueError, TypeError):
                    reviewed = None
            if reviewed is None and caption_images is not None and review_identity:
                review_failure = None
                try:
                    reviewed = review_body_surface_contact_samples(
                        template, selected_video, source_pose_reference,
                        caption_images=caption_images,
                        receipt_directory=body_support_dir / "body-surface-reviews",
                        review_identity=review_identity,
                        source_pose_reference_path=pose_reference_path,
                        source_pose_reference_sha256=pose_reference_sha256,
                    )
                except Exception as exc:
                    if is_storage_failure(exc):
                        raise
                    review_failure = _safe_review_failure(exc)
                    reviewed = None
            else:
                review_failure = None
            if not isinstance(reviewed, dict):
                unresolved = True
                unresolved_row = {
                    "contactId": template["contactId"],
                    "requirement": review_request["requirement"],
                    "record": template, "status": "unresolved",
                    "reason": "visual_review_unavailable",
                }
                if review_failure is not None:
                    unresolved_row["failure"] = review_failure
                review_rows.append(unresolved_row)
                continue
            result = reviewed.get("verifiedEvidence") or {}
            coverage = result.get("coverage") or {}
            rows = result.get("samples") or []
            complete = (coverage.get("allCanonicalPoseFramesObserved") is True
                        and len(rows) == len(template["sourceEvidence"]["observations"])
                        and all(row.get("contactState") != "unknown"
                                and row.get("visible") is True for row in rows))
            if not complete:
                if review_request["requirement"].get("disposition") == "discovery":
                    discovery_unresolved = True
                else:
                    unresolved = True
            record_out = reviewed.get("record")
            if (complete and isinstance(record_out, dict)
                    and any(row.get("contactState") == "direct_contact"
                            and row.get("visible") is True for row in rows)):
                try:
                    observed_support = _observed_body_surface_support_for(
                        record_out, observed_body_surface_supports)
                except ValueError:
                    observed_support = None
                    steps.append("generic_body_surface_support_rejected")
                if observed_support is not None:
                    try:
                        record_out = _attach_observed_body_surface_support(
                            record_out, observed_support)
                        steps.append("generic_body_surface_support_attached")
                    except ValueError:
                        steps.append("generic_body_surface_support_rejected")
            review_rows.append({
                "contactId": template["contactId"],
                "requirement": review_request["requirement"],
                "record": record_out,
                "receiptPath": reviewed.get("receiptPath"),
                "receiptSha256": reviewed.get("receiptSha256"),
                "coverage": coverage,
                "status": "observed" if complete else "unresolved",
            })
        regional_status = "insufficient_evidence" if unresolved else "observed"
        regional_evidence = {
            "schemaVersion": 1,
            "sourceVideoSha256": source_digest,
            "status": regional_status,
            "sourceApproval": False,
            "geometryApproval": False,
            "reviews": review_rows,
        }
        if pose_reference_path is not None and pose_reference_sha256:
            regional_evidence["sourcePoseReferencePath"] = str(pose_reference_path)
            regional_evidence["sourcePoseReferenceSha256"] = pose_reference_sha256
        if caption_images is None and unresolved:
            # An unavailable refresh cannot replace a retained exact-source
            # receipt with a generated template or erase its adjudication ref.
            steps.append("generic_body_surface_review_unavailable_preserved_existing")
        else:
            evidence["bodySurfaceContactEvidence"] = regional_evidence
            if discovery_unresolved:
                evidence["bodySurfaceContactEvidence"]["discoveryStatus"] = "insufficient_evidence"
            refreshed = True
            steps.append("generic_body_surface_review")
            if persist_evidence:
                if persist_fn(candidate_workspace, source_digest, evidence):
                    persisted = True
                else:
                    evidence["bodySurfaceContactEvidence"]["status"] = "insufficient_evidence"
                    evidence["bodySurfaceContactEvidence"]["persistenceAvailable"] = False

    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose,
        selected_video_path=selected_video,
    )
    if contract_status.get("status") == "contradicted":
        if refreshed and not persisted and persist_evidence:
            persisted = persist_fn(candidate_workspace, source_digest, evidence)
        return _stage_result(
            evidence=evidence, readiness=readiness,
            contract_status=contract_status, refreshed=refreshed,
            persisted=persisted, steps=steps, contradiction=True,
            timeline_status=timeline_status,
        )

    pending_foot_inference = _pending_required_foot_ground_material_inference(
        candidate_workspace, contract, evidence, readiness, selected_video,
        source_pose, source_pose_reference,
    )
    if pending_foot_inference:
        steps.append("required_foot_ground_material_inference_pending")
    if (refreshed and readiness.get("passed") and not persisted
            and persist_evidence):
        if persist_fn(candidate_workspace, source_digest, evidence):
            persisted = True
        else:
            readiness = _downgrade_for_persistence_failure(readiness)

    unresolved_ground_review = bool(
        readiness.get("passed")
        and source_pose_reference is not None
        and source_pose is not None
        and any(
            bso.source_sole_review_side_eligibility(
                evidence,
                source_pose_reference.get("pose") or {},
                side,
                ground_contact_mode=ground_contact_mode,
            ) == bso.UNRESOLVED_CONTINUOUS_GROUND_SOLE_REVIEW
            for side in ("left", "right")
        )
    )
    interval_review = None
    if ((not readiness.get("passed") or unresolved_ground_review)
            and not pending_foot_inference):
        # A coarse moving/unknown foot label over an unresolved patch can still
        # hide a real ground stance. Schedule one bounded native-frame review
        # only for that unresolved case, never for ordinary ready sources.
        interval_review = bso.observe_stationary_sole_intervals(
            selected_video,
            source_pose_reference,
            evidence,
            caption_images,
            stance_cache_dir,
            ground_contact_mode=ground_contact_mode,
        )
        if interval_review is not None:
            evidence["stationarySoleIntervalReview"] = interval_review
            from exercise_motion_pkg.sole_transition import reconcile
            dense_refresh = reconcile(
                evidence, lambda candidate: refresh_source_foot_contacts_from_dense_sole_review(
                    candidate, selected_video, source_pose))
            if dense_refresh is not None:
                evidence = dense_refresh
                refreshed = True
            review_persisted = (
                persist_fn(candidate_workspace, source_digest, evidence)
                if persist_evidence else False
            )
            persisted = persisted or review_persisted
            # Readiness must judge the same in-memory derivation even when
            # persistence failed; otherwise a negative material proof
            # discovered here would not block admission.
            readiness = current_support_readiness()
            if (refreshed and readiness.get("passed")
                    and not review_persisted and persist_evidence):
                readiness = _downgrade_for_persistence_failure(readiness)

    # Foot-interval evidence is independent of an unresolved body-region
    # requirement; do not short-circuit before the bounded review above.
    contract_status = contract_status_fn(
        contract, evidence, source_pose=source_pose,
        selected_video_path=selected_video,
    )
    if contract_status.get("status") == "contradicted":
        if refreshed and not persisted and persist_evidence:
            persisted = persist_fn(candidate_workspace, source_digest, evidence)
        return _stage_result(
            evidence=evidence, readiness=readiness,
            contract_status=contract_status, refreshed=refreshed,
            persisted=persisted, steps=steps, contradiction=True,
            timeline_status=timeline_status,
        )
    if contract_status.get("status") == "insufficient_evidence":
        if refreshed and not persisted and persist_evidence:
            persisted = persist_fn(candidate_workspace, source_digest, evidence)
        contract_pending = list(contract_status.get("pendingInferenceRequirements") or [])
        readiness_reasons = list(readiness.get("rejectionReasons") or [])
        stage_contract_pending = []
        for item in contract_pending:
            staged = dict(item) if isinstance(item, dict) else item
            requirement = staged.get("requirement") if isinstance(staged, dict) else None
            if (isinstance(requirement, dict)
                    and requirement.get("region") == "upper_back"
                    and "body_surface_contact_source_evidence_unavailable" in readiness_reasons):
                staged["accountsForReadinessReasons"] = [
                    "body_surface_contact_source_evidence_unavailable",
                ]
            stage_contract_pending.append(staged)
        pending_requirements = [*stage_contract_pending, *pending_foot_inference]
        contract_failures = list(contract_status.get("failures") or [])
        contract_failures_accounted = bool(contract_pending) and all(
            failure in {
                f"required_{item.get('requirement', {}).get('region')}_"
                f"{item.get('requirement', {}).get('side')}_support_unobserved"
                for item in contract_pending if isinstance(item, dict)
            }
            for failure in contract_failures
        )
        readiness_reasons_accounted = (
            readiness.get("passed") is True
            or (bool(pending_requirements) and bool(readiness_reasons)
                and all(reason in set(
                    account for item in pending_foot_inference
                    for account in item.get("accountsForReadinessReasons", [])
                ) | {
                    account for item in stage_contract_pending if isinstance(item, dict)
                    for account in item.get("accountsForReadinessReasons", [])
                } for reason in readiness_reasons))
        )
        pending_route = bool(pending_requirements and contract_failures_accounted
                             and readiness_reasons_accounted)
        return _stage_result(
            evidence=evidence, readiness=readiness,
            contract_status=contract_status, refreshed=refreshed,
            persisted=persisted, steps=steps, contract_insufficient=True,
            timeline_status=timeline_status,
            unresolved_ground_review=unresolved_ground_review,
            stationary_sole_review_attempted=interval_review is not None,
            reconstruction_only_pending_inference=pending_route,
            pending_inference_requirements=pending_requirements,
        )

    if (not readiness.get("passed")
            and (evidence.get("stationarySoleIntervalReview")
                 or review_step == "selected_negative_support_review_attached")
            and refreshed and not persisted and persist_evidence):
        persisted = persist_fn(candidate_workspace, source_digest, evidence)

    # Pending inference is decided last: only what the applicable observation, reclassification
    # and stance review above could not resolve is allowed to fall back to a reconstruction-only
    # hypothesis. It reads the reconciled evidence and never promotes unknown contact.
    pending_foot_stage = produce_pending_foot_reconstruction_stage(
        candidate_workspace, selected_video, contract, evidence, source_pose,
        source_pose_reference=source_pose_reference, contract_status=contract_status, steps=steps,
        refreshed=refreshed,
        persisted=persisted or (bool(refreshed and persist_evidence)
                                and persist_fn(candidate_workspace, source_digest, evidence)),
        timeline_status=timeline_status,
        stationary_sole_review_attempted=interval_review is not None,
    )
    if pending_foot_stage is not None:
        return pending_foot_stage

    return _stage_result(
        evidence=evidence, readiness=readiness,
        contract_status=contract_status, refreshed=refreshed,
        persisted=persisted, steps=steps,
        timeline_status=timeline_status,
        unresolved_ground_review=unresolved_ground_review,
        stationary_sole_review_attempted=interval_review is not None,
    )
