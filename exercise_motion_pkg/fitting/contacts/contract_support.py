"""Match typed support requirements to exact contact and surface evidence."""
from __future__ import annotations

from pathlib import Path
from typing import Any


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
    from .support_claims import _has_timed_direct_contact, observed_body_support_contacts
    from .sole_support import _has_timed_regional_direct_contact
    from ...contracts.support_answers import validated_body_support_answer, validated_body_support_contact_timeline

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
        from .surface_evidence import verify_body_surface_contact_evidence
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
