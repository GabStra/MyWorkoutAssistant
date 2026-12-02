"""One bounded whole-body source-start fit with retained rejected candidates."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.native_foot_geometry import with_native_foot_profile
from exercise_motion_pkg.source_grounded_support import (
    playback_sole_gaps, promote_observed_ground_support)
from exercise_motion_pkg.source_initialization import source_initialized_candidate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--generation-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=420.)
    parser.add_argument("--evaluations", type=int, default=12)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    source = read(args.source)
    source["nativeFootGeometry"] = with_native_foot_profile(source["nativeFootGeometry"])
    source["sourceFootSupportEvidence"] = promote_observed_ground_support(
        source["sourceFootSupportEvidence"])
    generation = read(args.generation_report)["report"]
    authority = motion.root_travel_authority_from_generation_fit_report(
        generation, solver_input_payload=source)
    if authority is None:
        raise ValueError("generation report lacks matching source authority")
    seed = source_initialized_candidate(read(args.candidate))
    receipt = {"promoted": False, "sourceDigest": motion.canonical_solver_input_digest(source),
               "candidateSha256": hashlib.sha256(args.candidate.read_bytes()).hexdigest(),
               "captures": [], "derivatives": []}

    def write(name, value):
        (args.output / name).write_text(json.dumps(value, indent=2, default=str))

    if args.validate_only:
        retained = read(args.output / "receipt.json")
        if any(retained[key] != receipt[key]
               for key in ("sourceDigest", "candidateSha256")):
            raise ValueError("retained fit input identity mismatch")
        receipt = retained
    else:
        write("seed.json", seed)
    original_solver = motion.solve_trajectory

    def checked_solver(residual, initial, pattern, max_evaluations, **kwargs):
        # Exercise the exact generation callable before spending the fit budget.
        # Whole-body analytic/sparse columns must agree with the actual residual.
        from scipy.sparse import vstack
        started = monotonic()
        base = np.asarray(residual(initial))
        local, tail = kwargs.get("local_jacobian"), kwargs.get("tail_jacobian")
        if local is None:
            raise ValueError("whole-body hybrid Jacobian unavailable")
        jacobian = local(initial)
        if tail is not None:
            jacobian = vstack([jacobian, tail(initial)], format="csr")
        if jacobian.shape != (base.size, np.size(initial)):
            raise ValueError("whole-body derivative/residual shape mismatch")
        direction = np.random.default_rng(1723).normal(size=np.size(initial))
        direction /= np.linalg.norm(direction)
        step = 1e-5
        measured = (residual(initial + step * direction)
                    - residual(initial - step * direction)) / (2. * step)
        predicted = jacobian @ direction
        error = float(np.linalg.norm(measured - predicted)
                      / max(np.linalg.norm(measured), 1e-12))
        entry = {"seconds": monotonic() - started, "shape": jacobian.shape,
                 "nonzeroColumns": int(np.count_nonzero(
                     np.asarray(jacobian.power(2).sum(axis=0)))),
                 "directionalRelativeError": error,
                 "measuredNorm": float(np.linalg.norm(measured))}
        receipt["derivatives"].append(entry)
        write("receipt.json", receipt)
        print("READINESS", entry, flush=True)
        if not np.isfinite(error) or error > .05 or entry["measuredNorm"] == 0.:
            raise ValueError("whole-body derivative readiness failed")
        return original_solver(residual, initial, pattern, max_evaluations,
                               initial_jacobian=jacobian, **kwargs)

    def capture(candidate, report, input_payload):
        name = f"capture-{len(receipt['captures']) + 1}.json"
        write(name, {"candidatePayload": candidate, "report": report})
        receipt["captures"].append(name)
        return name

    if args.validate_only:
        saved = read(args.output / "fit.json")
        fitted, report = saved["candidatePayload"], saved["report"]
    else:
        started = monotonic()
        motion.solve_trajectory = checked_solver
        try:
            with motion.capture_rejected_fit_candidate(capture):
                fitted, report = motion.fit_controlled_motion(
                    source, warm_start_candidate=deepcopy(seed),
                    _root_travel_target_authority=authority,
                    max_evaluations=args.evaluations, timeout_seconds=args.seconds)
        finally:
            motion.solve_trajectory = original_solver
            receipt["elapsedSeconds"] = monotonic() - started
            write("receipt.json", receipt)
        write("fit.json", {"candidatePayload": fitted, "report": report})
    records = [read(args.output / name) for name in receipt["captures"]]
    if report.get("applied"):
        records.append({"candidatePayload": fitted, "report": report})
    if not records:
        print("NO_CANDIDATE", report.get("reason"), flush=True)
        return
    # Select by full checks, not objective cost; every result remains unpromoted.
    record = max(records, key=lambda item: sum(
        value is True for value in item["report"].get("checks", {}).values()))
    # A warm-start report is not a new generation authority. Reuse the verified
    # original generation target rather than trying to authenticate its child
    # report as an independent generation (which fails closed during replay).
    validated, validation = motion.validate_controlled_motion_candidate(
        source, record["candidatePayload"], timeout_seconds=180.,
        root_travel_target_authority=authority)
    write("validated.json", validated)
    gaps, _ = playback_sole_gaps(
        validated, np.arange(len(validated["frames"]) * 4) / 4.)
    receipt["checks"] = validation.get("checks")
    receipt["denseSolesMm"] = {
        side: {"minimum": float(values.min() * 1000),
               "maximum": float(values.max() * 1000)}
        for side, values in gaps.items()}
    receipt["validatedSha256"] = hashlib.sha256(
        (args.output / "validated.json").read_bytes()).hexdigest()
    write("validation.json", validation)
    write("receipt.json", receipt)
    print("RESULT", receipt["checks"], receipt["denseSolesMm"], flush=True)


if __name__ == "__main__":
    main()
