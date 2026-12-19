#!/usr/bin/env python3
"""Fast single-window controlled_motion replay from a saved fit-*.json receipt.

Bypasses discovery, GVHMR, FECO, VLM, Playwright, and sibling windows so a
single controlled-motion iteration takes ~2 minutes instead of ~25 minutes.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay fit_controlled_motion() from a fit-*.json receipt.")
    parser.add_argument("receipt", type=Path, help="Path to fit-*.json receipt.")
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON output path for the report.")
    args = parser.parse_args()

    receipt_path = args.receipt.resolve()
    if not receipt_path.is_file():
        print(f"Receipt not found: {receipt_path}", file=sys.stderr)
        return 2

    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from exercise_motion_pkg.controlled_motion import fit_controlled_motion

    data = json.loads(receipt_path.read_text(encoding="utf-8"))
    payload = data["payload"]

    started = time.monotonic()
    fitted, report = fit_controlled_motion(payload, timeout_seconds=args.timeout_seconds)
    elapsed = round(time.monotonic() - started, 2)

    checks = report.get("checks") or {}
    failed_checks = [k for k, v in checks.items() if v is False]
    playback = report.get("playback") or {}
    admission = playback.get("admissionChecks") or {}
    failed_admission = [k for k, v in admission.items() if v is False]
    sa = report.get("sourceSupportAuthority") or {}
    eq = report.get("equipment") or {}
    eq_scene = eq.get("scene") or {}
    ms = playback.get("materialShoes") or {}

    summary = {
        "receipt": str(receipt_path),
        "elapsedSeconds": elapsed,
        "applied": bool(report.get("applied")),
        "reason": report.get("reason"),
        "failureStage": report.get("failureStage"),
        "detail": report.get("detail"),
        "sourceSupportAuthority": {
            "status": sa.get("status"),
            "observedSupportAnchorSampleCount": sa.get("observedSupportAnchorSampleCount"),
        },
        "failedChecks": failed_checks,
        "failedAdmissionChecks": failed_admission,
        "equipmentClearanceMeters": eq_scene.get("minimumClearanceMeters"),
        "materialShoePenetrationMeters": ms.get("maximumSurfacePenetrationMeters"),
    }
    print(json.dumps(summary, indent=2))

    if args.output is not None:
        args.output.resolve().write_text(
            json.dumps(
                {"summary": summary, "report": report},
                indent=2,
                default=lambda o: o.tolist() if hasattr(o, "tolist") else (o.item() if callable(getattr(o, "item", None)) else str(o)),
            ),
            encoding="utf-8",
        )

    return 0 if report.get("applied") else 1


if __name__ == "__main__":
    raise SystemExit(main())
