#!/usr/bin/env python3
"""Replay controlled-motion fitting on a retained baked-motion payload."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from exercise_motion_pkg import controlled_motion
from exercise_motion_pkg.sequence_stabilization import pose_digest
# The sealed replay writer owns the shared numpy-aware JSON boundary; reuse it
# here instead of keeping the same ndarray serialization failure in this
# adjacent replay path.
from scripts.replay_exercise_motion_fit import json_compatible


def _canonical_digest(value: Any) -> str:
    text = json.dumps(
        json_compatible(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rejected_candidate_record(
    candidate: dict[str, Any],
    fit_report: dict[str, Any],
    input_payload: dict[str, Any],
    *,
    input_path: Path,
    input_sha256: str,
) -> dict[str, Any]:
    """Persist one exact rejected candidate with its frozen constraints.

    The candidate payload is the real solver pose (including ``fixedRig`` when
    present) and the report is the captured validation snapshot that already
    carries ``fitContext``. Both are needed to replay the same candidate without
    re-solving.
    """
    record: dict[str, Any] = {
        "schema": "controlled_motion_rejected_candidate_v1",
        "capturedAtUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sourceInputPath": str(input_path),
        "sourceInputSha256": input_sha256,
        "inputPayloadDigest": _canonical_digest(input_payload),
        "candidatePayloadDigest": _canonical_digest(candidate),
        "candidatePayload": candidate,
        "report": fit_report,
    }
    try:
        record["candidatePoseDigest"] = pose_digest(candidate)
    except Exception as error:  # diagnostic only; never mask the fit result
        record["candidatePoseDigestError"] = f"{type(error).__name__}: {error}"
    try:
        record["candidateSourceEvidenceDigest"] = (
            controlled_motion.controlled_motion_fit_source_evidence_digest(candidate)
        )
    except Exception as error:
        record["candidateSourceEvidenceDigestError"] = f"{type(error).__name__}: {error}"
    return record


def _captured_cycle_selection(payload: dict[str, Any]) -> dict[str, Any]:
    fit_report = payload.get("controlledMotionFit")
    attempts = fit_report.get("cycleSelectionAttempts") if isinstance(fit_report, dict) else None
    if not isinstance(attempts, list):
        raise ValueError("Payload has no captured controlledMotionFit.cycleSelectionAttempts")
    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        selection = attempt.get("selection")
        if (
            isinstance(selection, dict)
            and selection.get("kind") != "retained_interval"
            and isinstance(selection.get("startFrame"), int)
            and isinstance(selection.get("stopFrameExclusive"), int)
        ):
            return copy.deepcopy(selection)
    raise ValueError("Captured fit report has no source-cycle selection to replay")


def _prepare_payload(payload: dict[str, Any], *, captured_cycle: bool) -> tuple[dict[str, Any], dict[str, Any] | None]:
    replay_payload = copy.deepcopy(payload)
    if not captured_cycle:
        return replay_payload, None
    if replay_payload.get("fixedRig"):
        raise ValueError("Cannot replay a source-cycle fit from a fixed-rig payload")
    selection = _captured_cycle_selection(replay_payload)
    fit_report = replay_payload.get("controlledMotionFit")
    source_preflight = (
        fit_report.get("sourceCyclePreflight")
        if isinstance(fit_report, dict)
        else None
    )
    if isinstance(source_preflight, list):
        replay_payload["sourceCyclePreflight"] = copy.deepcopy(source_preflight)
    frame_count = len(replay_payload.get("frames") or [])
    start = selection["startFrame"]
    stop = selection["stopFrameExclusive"]
    if not (0 <= start < stop <= frame_count) or stop - start < 7:
        raise ValueError("Captured cycle selection falls outside the retained motion payload")
    fps = float(replay_payload.get("fps") or 30.0)
    replay_payload["loop"] = {
        **(replay_payload.get("loop") if isinstance(replay_payload.get("loop"), dict) else {}),
        "enabled": True,
        "startFrame": 0,
        "endFrame": max(0, frame_count - 1),
        "durationSec": frame_count / fps,
        "transition": "continuous",
        "label": "Retained full input for captured source-cycle replay",
    }
    replay_payload["observedCycleProposals"] = [selection]
    replay_payload.pop("loopCycleSelection", None)
    return replay_payload, selection


def _attempt_summary(report: dict[str, Any]) -> list[dict[str, Any]]:
    attempts = report.get("cycleSelectionAttempts")
    if not isinstance(attempts, list):
        return []
    return [
        {
            "selection": attempt.get("selection"),
            "reason": attempt.get("reason"),
            "elapsedSeconds": attempt.get("elapsedSeconds"),
            "reportedFitElapsedSeconds": attempt.get("reportedFitElapsedSeconds"),
            "applied": (attempt.get("fitReport") or {}).get("applied"),
            "checks": attempt.get("checks"),
        }
        for attempt in attempts
        if isinstance(attempt, dict)
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path, help="Retained baked-motion JSON")
    parser.add_argument("--timeout-seconds", type=float, help="Hard cap for this candidate fit")
    parser.add_argument("--max-evaluations", type=int, help="Optional optimizer evaluation cap")
    parser.add_argument(
        "--repeat-captured-cycle",
        action="store_true",
        help="Replay the first source-cycle interval recorded in controlledMotionFit",
    )
    parser.add_argument(
        "--attempt-scope",
        choices=("production", "cyclic"),
        default="production",
        help="Use production fallback routing (default) or stop after cyclic attempts",
    )
    parser.add_argument("--output-payload", type=Path, help="Optional path for the fitted motion payload")
    parser.add_argument("--output-report", type=Path, help="Optional path for the JSON replay report")
    parser.add_argument(
        "--capture-rejected-dir",
        type=Path,
        help="Dir to retain the exact rejected candidate pose and constraints; "
             "defaults to <output-or-input-parent>/rejected-candidates",
    )
    parser.add_argument(
        "--no-capture-rejected",
        action="store_true",
        help="Explicitly disable rejected-candidate retention (capture is on by default)",
    )
    parser.add_argument(
        "--warm-start-candidate",
        type=Path,
        help="Retained candidate payload used as the exact warm-start seed",
    )
    parser.add_argument(
        "--root-travel-target-meters",
        type=float,
        help="Retained root-travel target authority for a warm-start fit",
    )
    args = parser.parse_args()

    input_bytes = args.payload.read_bytes()
    payload = json.loads(input_bytes)
    if not isinstance(payload, dict) or not isinstance(payload.get("frames"), list):
        parser.error("payload must be a baked-motion JSON object with frames")
    try:
        replay_payload, captured_selection = _prepare_payload(
            payload,
            captured_cycle=args.repeat_captured_cycle,
        )
    except ValueError as error:
        parser.error(str(error))

    warm_start_candidate = (
        json.loads(args.warm_start_candidate.read_text(encoding="utf-8"))
        if args.warm_start_candidate is not None
        else None
    )
    # A production attempt must never return its input while silently dropping
    # the exact rejected pose. Retention is on by default; the existing capture
    # owner writes one immutable record per rejected candidate.
    if args.no_capture_rejected:
        capture_rejected_dir = None
    else:
        capture_rejected_dir = args.capture_rejected_dir
        if capture_rejected_dir is None:
            anchor = args.output_report or args.output_payload or args.payload
            capture_rejected_dir = anchor.parent / "rejected-candidates"
    fit_input_pose_digest = pose_digest(replay_payload)
    fit_input_source_evidence_digest = (
        controlled_motion.controlled_motion_fit_source_evidence_digest(replay_payload)
    )
    input_sha256 = hashlib.sha256(input_bytes).hexdigest()
    rejected_records: list[dict[str, Any]] = []

    def persist_rejected(
        candidate: dict[str, Any],
        captured_report: dict[str, Any],
        input_payload: dict[str, Any],
    ) -> dict[str, Any]:
        record = _rejected_candidate_record(
            candidate,
            captured_report,
            input_payload,
            input_path=args.payload.resolve(),
            input_sha256=input_sha256,
        )
        assert capture_rejected_dir is not None
        capture_rejected_dir.mkdir(parents=True, exist_ok=True)
        index = len(rejected_records) + 1
        path = capture_rejected_dir / (
            f"rejected-{index:03d}-{record['candidatePayloadDigest'][:16]}.json"
        )
        if path.exists():
            raise FileExistsError(f"refusing to overwrite captured candidate: {path}")
        path.write_text(
            json.dumps(json_compatible(record), indent=2) + "\n",
            encoding="utf-8",
        )
        reference = {
            "path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "candidatePayloadDigest": record["candidatePayloadDigest"],
        }
        if "candidatePoseDigest" in record:
            reference["candidatePoseDigest"] = record["candidatePoseDigest"]
        rejected_records.append(reference)
        return reference

    fit_kwargs = dict(
        max_evaluations=args.max_evaluations,
        timeout_seconds=args.timeout_seconds,
        cycle_only=args.attempt_scope == "cyclic",
    )
    if warm_start_candidate is not None:
        fit_kwargs["warm_start_candidate"] = warm_start_candidate
        if args.root_travel_target_meters is not None:
            fit_kwargs["_root_travel_target_meters"] = args.root_travel_target_meters
    started = time.perf_counter()
    if capture_rejected_dir is not None:
        with controlled_motion.capture_rejected_fit_candidate(persist_rejected):
            fitted_payload, fit_report = controlled_motion.fit_controlled_motion(
                replay_payload, **fit_kwargs)
    else:
        fitted_payload, fit_report = controlled_motion.fit_controlled_motion(
            replay_payload, **fit_kwargs)
    fit_report = {
        **fit_report,
        "fitInputPoseDigest": fit_input_pose_digest,
        "fitSourceEvidenceDigest": fit_report.get("fitSourceEvidenceDigest")
        or fit_input_source_evidence_digest,
    }
    # Keep the artifact self describing, matching the production caller. Without
    # this, a successful replay writes the new poses next to the input's stale fit
    # report, so later stages cannot safely reuse the accepted fit.
    fitted_payload["controlledMotionFit"] = fit_report
    elapsed = time.perf_counter() - started
    if args.output_payload:
        args.output_payload.parent.mkdir(parents=True, exist_ok=True)
        args.output_payload.write_text(
            json.dumps(json_compatible(fitted_payload), indent=2) + "\n",
            encoding="utf-8",
        )

    report = {
        "schema": "controlled_motion_fit_replay_v1",
        "input": str(args.payload.resolve()),
        "inputSha256": input_sha256,
        "outputPayload": str(args.output_payload.resolve()) if args.output_payload else None,
        "exerciseName": str(payload.get("title") or payload.get("exerciseName") or ""),
        "inputFrameCount": len(payload["frames"]),
        "outputFrameCount": len(fitted_payload.get("frames") or []),
        "inputSpineFoldFrameRatio": controlled_motion.source_spine_fold_frame_ratio(payload),
        "repeatedCapturedCycle": args.repeat_captured_cycle,
        "attemptScope": fit_report.get("attemptScope", args.attempt_scope),
        "checksScope": fit_report.get(
            "checksScope",
            "production_attempts_including_fallback"
            if args.attempt_scope == "production"
            else "cyclic_attempts_only",
        ),
        "capturedCycleSelection": captured_selection,
        "timeoutSeconds": args.timeout_seconds,
        "maxEvaluations": args.max_evaluations,
        "elapsedSeconds": round(elapsed, 3),
        "modelCalls": 0,
        "reconstructionRuns": 0,
        "applied": fit_report.get("applied"),
        "reason": fit_report.get("reason"),
        "retainedIntervalFit": fit_report.get("retainedIntervalFit"),
        "cycleRetryStopReason": fit_report.get("cycleRetryStopReason"),
        "reusedFit": fit_report.get("reused") is True,
        "attempts": [] if fit_report.get("reused") is True else _attempt_summary(fit_report),
        "retainedFitReportAttempts": (
            _attempt_summary(fit_report) if fit_report.get("reused") is True else []
        ),
        "fitReport": fit_report,
        "captureActive": capture_rejected_dir is not None,
        "captureRejectedDir": (
            str(capture_rejected_dir) if capture_rejected_dir is not None else None
        ),
        "warmStartCandidate": (
            str(args.warm_start_candidate) if args.warm_start_candidate else None
        ),
        "rejectedCandidates": rejected_records,
    }
    serialized = json.dumps(json_compatible(report), indent=2)
    if args.output_report:
        args.output_report.parent.mkdir(parents=True, exist_ok=True)
        args.output_report.write_text(serialized + "\n", encoding="utf-8")
    print(json.dumps(
        json_compatible(
            {key: value for key, value in report.items() if key != "fitReport"}),
        indent=2,
    ))
    # A rejected fit is a successful replay result; only malformed inputs or
    # runtime exceptions should produce a failing process exit code.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
