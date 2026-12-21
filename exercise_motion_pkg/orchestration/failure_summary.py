"""One-line, stage-owned explanation of why a bake attempt produced no movement."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_STAGE_LABELS = {
    "source_segment_detection": "Source detection",
    "raw_reconstruction_validation": "Source evidence",
    "reconstruction": "Reconstruction",
    "fit": "Production fit",
}


# Reasons that only restate or follow from an earlier rejection. The equipment
# scene and support geometry are produced by the controlled fit, so they are
# reported as missing whenever that fit was not applied.
_WRAPPER_REASONS = {"materialized_pre_render_rejected"}
_FIT_CONSEQUENCE_PREFIXES = ("equipment_scene_missing_or_invalid", "equipment_scene_detail:")


def owning_rejection_reasons(reasons: list[Any]) -> list[str]:
    """Drop wrapper and fit-consequence reasons so the owning cause leads."""
    texts = [str(reason) for reason in reasons]
    fit_rejected = "controlled_motion_fit_rejected" in texts
    owning = [text for text in texts
              if text not in _WRAPPER_REASONS
              and not (fit_rejected and text.startswith(_FIT_CONSEQUENCE_PREFIXES))]
    return owning or texts


def _label(result: dict[str, Any]) -> str:
    stage = str(result.get("failureStage") or result.get("activeStage") or "")
    owner = str(result.get("failureOwner") or "")
    return _STAGE_LABELS.get(stage) or owner.replace("_", " ").capitalize() or stage.replace("_", " ").capitalize() or "Candidate"


def earliest_actionable_failure(manifest: dict[str, Any]) -> str:
    """Name the owning stage and first reason of the first failed candidate.

    The full manifest stays the evidence; this is only the headline.
    """
    results = manifest.get("candidateResults") or []
    for result in results:
        if not isinstance(result, dict) or result.get("status") != "needs_source_review":
            continue
        for failure in result.get("failures") or []:
            if isinstance(failure, dict):
                tags = failure.get("reasonTags") or []
                issue = next((tag for tag in tags if str(tag).startswith(
                    ("paired_", "distinct_side_actions_"))), None)
                if issue:
                    return "Source review: " + issue.replace("_", " ")
    for result in results:
        if not isinstance(result, dict):
            continue
        status = str(result.get("status") or "")
        if status in {"", "selected", "recommended"}:
            continue
        failures = [f for f in result.get("failures") or [] if isinstance(f, dict)]
        first = failures[0] if failures else {}
        reason = str(first.get("message") or first.get("reason") or status)
        camera_issues = {
            "source_scene_camera_unverified": "Could not verify a static background",
            "source_pose_viewpoint_change": "Pose shows a change in viewpoint during the repetition",
            "source_scene_unstable_camera": "Camera moved during the repetition",
            "source_cut_scene_transition": "Repetition crosses a camera cut",
        }
        for tag in first.get("reasonTags") or []:
            if tag in camera_issues:
                return "Source selection: " + camera_issues[tag]
        source = first.get("evidence")
        if isinstance(source, dict):
            for evidence in source.get("candidateEvidence") or []:
                for key in ("sharedHoldEvidence", "elbowCycleEvidence"):
                    check = evidence.get(key) if isinstance(evidence, dict) else None
                    if isinstance(check, dict) and check.get("passed") is False and check.get("reason"):
                        return "Source review: " + check["reason"].replace("_", " ")
        fit = first.get("fitFailure")
        if isinstance(fit, dict) and fit.get("reason"):
            checks = list(fit.get("failedChecks") or [])
            if fit.get("phaseReason") and fit.get("reason") == "selected_interval_source_phase_rejected":
                checks.append(fit["phaseReason"])
            nested = fit.get("failedPlaybackChecks") or []
            if nested and "playback" in checks:
                checks[checks.index("playback")] = "playback: " + ", ".join(nested)
            detail = f" ({', '.join(checks)})" if checks else ""
            reason = f"{fit['reason']}{detail}: {reason}"
        details = first.get("details")
        if isinstance(details, list) and details and not first.get("message"):
            reason = f"{reason} ({', '.join(str(d) for d in details[:2])})"
        rejection_reasons = first.get("rejectionReasons")
        if isinstance(rejection_reasons, list) and rejection_reasons and not first.get("message"):
            reason = f"{reason} ({', '.join(owning_rejection_reasons(rejection_reasons)[:2])})"
        stage = str(first.get("failureStage") or "")
        label = _STAGE_LABELS.get(stage) or _label(result)
        return f"{label}: {reason.splitlines()[0][:200]}"
    return "No candidate result recorded."


def _recorded_at(payload: dict[str, Any], fallback: float) -> float:
    """The manifest's own recorded time when it has one, else its file time.

    ``generatedAt`` (selection manifests) and ``artifactLifecycle.updatedAt``
    (candidate bake manifests) are written by the attempt itself, so they survive
    copies and touches that change a file's modification time.
    """
    from datetime import datetime

    lifecycle = payload.get("artifactLifecycle") if isinstance(payload.get("artifactLifecycle"), dict) else {}
    for value in (payload.get("generatedAt"), lifecycle.get("updatedAt")):
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value).timestamp()
            except ValueError:
                continue
    return fallback


def latest_attempt_manifest(workspace: Path) -> dict[str, Any] | None:
    """The newest recorded result under a bake workspace.

    ``selection_manifest.json`` is only rewritten when an attempt finishes selection,
    so after a later attempt it describes an older run. The archived per-attempt
    selection manifests and each candidate's own ``review/bake_manifest.json`` are
    written by the attempt that produced them; the one with the newest explicit
    recorded time (file time only when it has none) is the current attempt's result.
    """
    workspace = Path(workspace)
    files = [(f, False) for f in (workspace / "selection_manifest.json",
                                  *workspace.glob("attempt_manifests/selection_manifest.attempt-*.json"))]
    files += [(f, True) for f in workspace.glob("*/review/bake_manifest.json")]
    newest: tuple[float, dict[str, Any], bool] | None = None
    for path, per_candidate in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            modified = path.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        recorded = _recorded_at(payload, modified)
        if newest is None or recorded > newest[0]:
            newest = (recorded, payload, per_candidate)
    if newest is None:
        return None
    return {"candidateResults": [newest[1]]} if newest[2] else newest[1]


def earliest_actionable_failure_from_path(path: Path) -> str:
    path = Path(path)
    try:
        manifest = latest_attempt_manifest(path) if path.is_dir() else json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "Selection manifest unreadable."
    return earliest_actionable_failure(manifest) if isinstance(manifest, dict) else "No candidate result recorded."


def source_recovery_allowed(manifest: dict[str, Any]) -> bool:
    """Only spend another source turn for evidence failures, never solver or runtime failures."""
    results = manifest.get("candidateResults") or []
    return bool(results) and all(
        isinstance(result, dict)
        and not any(str(tag).startswith(('paired_', 'distinct_side_actions_'))
                    for failure in result.get("failures") or [] if isinstance(failure, dict)
                    for tag in failure.get("reasonTags") or [])
        and (result.get("failureOwner") == "source_evidence"
             or result.get("activeStage") in {"source_gate", "source_segment_detection"})
        and not any(f.get("fitFailure") for f in result.get("failures") or [] if isinstance(f, dict))
        for result in results
    )



def _run_as_script():
    import sys

    if len(sys.argv) == 3 and sys.argv[2] == "--decision":
        manifest = latest_attempt_manifest(Path(sys.argv[1])) or {}
        print(json.dumps(dict(headline=earliest_actionable_failure(manifest),
                              recover=source_recovery_allowed(manifest))))
        raise SystemExit(0)
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m exercise_motion_pkg.failure_summary <selection_manifest.json | bake workspace>")
    print(earliest_actionable_failure_from_path(Path(sys.argv[1])))


if __name__ == "__main__":
    _run_as_script()
