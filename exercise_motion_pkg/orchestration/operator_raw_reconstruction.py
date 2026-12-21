"""Operator-only raw reconstruction lane; never a source-selection clearance."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from exercise_motion_pkg import bake_and_rank as motion
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock


_FILES = ("parent", "video", "clock", "contract", "phase", "diagnostic", "runner", "attestation")
_PHASE_FAILURE = "source_phase_missing_sample_coverage"
_JUDGMENTS = dict.fromkeys(
    ("phase_1_observed", "phase_2_observed", "same_execution", "completion_observed"), "observed"
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def attempt_operator_raw_reconstruction(
    *,
    workspace: Path,
    operator_pins: dict[str, tuple[Path, str]] | None = None,
    run_reconstruction_exclusive: motion.ReconstructionExclusiveRunner,
    body_model_root: Path | None = None,
) -> dict[str, Any]:
    """Only a trusted caller may supply these pins. Never derive them from a manifest."""
    _require(operator_pins is not None and set(operator_pins) == set(_FILES),
             "Explicit out-of-band operator pins are required")
    assert operator_pins is not None
    workspace = workspace.resolve()
    paths = {name: path.resolve(strict=True) for name, (path, _) in operator_pins.items()}
    pins = {name: digest for name, (_, digest) in operator_pins.items()}
    _require(paths["attestation"].name == "host-observed-attestation.json",
             "Expected host-observed-attestation.json")

    def verified_bytes(name: str) -> bytes:
        data = paths[name].read_bytes()
        _require(hashlib.sha256(data).hexdigest() == pins[name], f"Operator pin mismatch: {name}")
        return data

    def document(name: str) -> dict[str, Any]:
        data = json.loads(verified_bytes(name).decode("utf-8-sig"))
        _require(isinstance(data, dict), f"Invalid operator document: {name}")
        return data

    for name in ("parent", "video", "runner"):
        _require(motion.file_sha256(paths[name]) == pins[name], f"Operator pin mismatch: {name}")
    verified_bytes("clock")
    clock = load_verified_source_frame_clock(paths["clock"], expected_video_path=paths["video"])
    ordinals = clock.get("exactOrdinalInterval", {}).get("sourceOrdinals")
    _require(Path(clock["sourceVideoPath"]).resolve() == paths["parent"]
             and clock["sourceVideoSha256"] == pins["parent"]
             and clock["outputVideoSha256"] == pins["video"]
             and bool(ordinals) and len(ordinals) == clock["outputFrameCount"],
             "Clock is not bound to the exact parent/child interval")
    contract = document("contract")
    metrics = document("phase")["metrics"]
    phase_digest = motion.exact_phase_authority_sha256(metrics)
    _require(metrics.get("sourceVideoSha256") == pins["video"]
             and Path(metrics["sourceVideoPath"]).resolve() == paths["video"]
             and metrics.get("passed") is False
             and metrics.get("reason") == _PHASE_FAILURE
             and not motion.exact_source_validation_effectively_passed(metrics),
             "Not the bound failed numerical phase receipt")
    diagnostic = document("diagnostic")
    context = diagnostic["visualEvidenceContext"]
    review = diagnostic["visualReview"]
    _require(
        context.get("scope") == review.get("mode") == "visual_only_exact_candidate"
        and context.get("parentVideoSha256") == pins["parent"]
        and context.get("sourceVideoSha256") == pins["video"]
        and context.get("clockSha256") == pins["clock"]
        and context.get("contractSha256") == motion.exercise_motion_contract_prompt_sha256(contract)
        and context.get("exactPhaseReceiptSha256") == diagnostic.get("numericalPhaseReceiptSha256") == phase_digest
        and context.get("parentFrameIndices") == ordinals
        and diagnostic.get("exposureCount") == len(ordinals)
        and diagnostic.get("numericalPhaseReason") == _PHASE_FAILURE,
        "Diagnostic review addresses a different source, clock, contract or phase receipt",
    )
    _require(diagnostic.get("visualStatus") == "observed"
             and review.get("qualitativeJudgments") == _JUDGMENTS
             and review.get("unresolvedReason") is None
             and all(diagnostic.get(key) is False for key in
                     ("numericalPhasePassed", "reconstructionAuthorized",
                      "anatomicalIdentityEstablished", "contactEstablished")),
             "Diagnostic review is failed, unclear, or exceeds qualitative scope")
    attestation = document("attestation")
    command = attestation.get("command", "").split()
    _require(
        attestation.get("schema") == "host-observed-review-attestation/v1"
        and attestation.get("receiptSha256") == pins["diagnostic"]
        and Path(attestation["receiptPath"]).resolve() == paths["diagnostic"]
        and attestation.get("runnerSha256") == pins["runner"]
        and len(command) == 3 and command[0] == "python" and command[-1] == "--live"
        and Path(command[1]).resolve() == paths["runner"]
        and type(attestation.get("processExitCode")) is int
        and attestation["processExitCode"] == 0
        and attestation.get("observedVisualStatus") == "observed"
        and attestation.get("reconstructionAuthorized") is False
        and attestation.get("numericalPhasePassed") is False,
        "Host observation does not bind the successful live diagnostic runner and receipt",
    )
    source_pose = Path(metrics["sourcePoseReferencePath"]).resolve(strict=True)
    _require(motion.file_sha256(source_pose) == metrics.get("sourcePoseReferenceSha256"),
             "Retained source pose reference changed")
    _require(callable(run_reconstruction_exclusive), "An exclusive reconstruction runner is required")
    workspace.mkdir(parents=False, exist_ok=False)
    receipt = {
        "disposition": "raw_reconstruction_attempt_only",
        "provenance": "Local host observation; raw HTTP request and response were not retained.",
        "operatorPins": pins,
        "numericalPhasePassed": False,
        "numericalPhaseReason": _PHASE_FAILURE,
        "numericalPhaseReceiptSha256": phase_digest,
        "anatomicalIdentityEstablished": False,
        "contactEstablished": False,
        "finalApproval": False,
        "requiredChecks": ["raw_motion", "anatomical_identity", "support", "physical", "playback"],
    }
    (workspace / "operator-entry.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")

    class RawBoundaryReached(Exception):
        pass

    def stop_after_raw_gate(path: Path) -> None:
        gate = motion.evaluate_raw_reconstruction_motion_gate(
            path, source_pose_reference_path=source_pose, exercise_motion_contract=contract,
        )
        raw_receipt = {**receipt, "rawMotionPath": str(path), "rawMotionGate": gate}
        (workspace / "raw-boundary.json").write_text(json.dumps(raw_receipt, indent=2), encoding="utf-8")
        if gate.get("passed") is not True:
            raise motion.RawMotionRejected(gate)
        raise RawBoundaryReached

    def guarded_exclusive(operation):
        def recheck_and_run():
            for name in ("parent", "video", "clock"):
                _require(motion.file_sha256(paths[name]) == pins[name], f"Operator pin changed: {name}")
            return operation()

        return run_reconstruction_exclusive(recheck_and_run)

    try:
        motion.run_generation_pipeline(
            motion.GenerateRequest(
                exercise_slug="operator-raw-attempt", workspace=workspace, video_path=paths["video"],
                source_frame_clock_path=paths["clock"], body_model_root=body_model_root,
                reuse_reconstruction_cache=False, spinepose_enabled=False,
                allow_incomplete_reconstruction_boundary_crop=False,
                reconstruction_timeout_seconds=600,
            ),
            run_reconstruction_exclusive=guarded_exclusive,
            raw_motion_validator=stop_after_raw_gate,
        )
    except RawBoundaryReached:
        return {**receipt, "rawMotionGatePassed": True}
    raise RuntimeError("Generation returned without reaching the mandatory raw motion gate")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in _FILES:
        parser.add_argument(f"--{name}", nargs=2, metavar=("PATH", "SHA256"), required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--body-model-root", type=Path, required=True)
    parser.add_argument("--shared-llama-session-dir", type=Path, required=True)
    args = parser.parse_args()
    _require(any((args.body_model_root / relative).is_file()
                 for relative in ("SMPL_NEUTRAL.pkl", "smpl/SMPL_NEUTRAL.pkl")),
             "Missing neutral body model")
    _require((args.shared_llama_session_dir / ".motion_workspace.owner.json").is_file(),
             "Missing managed llama server owner")
    pins = {name: (Path(getattr(args, name)[0]), getattr(args, name)[1]) for name in _FILES}
    session = motion.LazyLlamaCppVisionSession(motion.BakeAndRankRequest(
        candidates_json=pins["contract"][0], workspace=args.workspace, body_model_root=args.body_model_root,
        llama_cpp_base_url="http://127.0.0.1:8090", llama_cpp_auto_start_server=False,
        shared_llama_server=True, shared_llama_server_session_dir=args.shared_llama_session_dir,
    ))
    try:
        result = attempt_operator_raw_reconstruction(
            workspace=args.workspace, operator_pins=pins, body_model_root=args.body_model_root,
            run_reconstruction_exclusive=session.run_without_llama_overlap,
        )
        print(json.dumps(result, indent=2))
    finally:
        session.close()



def _run_as_script():
    main()


if __name__ == "__main__":
    _run_as_script()
