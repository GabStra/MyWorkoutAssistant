import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import operator_raw_reconstruction as entry


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "build/exercise_motion/bulgarian-split-squat-source-screen"
LIVE = BASE / "v2946-role-caller-live"
EXACT_PINS = {
    "parent": (BASE / "physitrack-8a54f9de.mp4",
               "88951138b0a6c85e49ef7b3e0a50f8d295349cdee77e9286210d9cb9830b41ed"),
    "video": (BASE / "physitrack-8a54f9de-330-405.mp4",
              "a8a2c67a1a7c6924188d9c9812665646ef5aff2e15dcbab91853eb05d919fc7d"),
    "clock": (BASE / "physitrack-8a54f9de-330-405.source_frame_clock.json",
              "fe6546c83709fe78bb3bcb77a3c15e64c235b63543027f2c7502260745a293fd"),
    "contract": (ROOT / ".scratch/goal-contact-continuation/bulgarian-current-source-review-v542"
                 "/run-20261116T081312.870222Z/current-contract.json",
                 "686272a1b0dea699b9131de178992c85bfabf0ee4ac9a7368b07e124d33f73c2"),
    "phase": (BASE / "v2921-cpu-replay/exact_source_phase_validation.json",
              "0d507652f39097533b79a9775e9a8456998dd6d70befc9d2e1e3f632288f4468"),
    "diagnostic": (LIVE / "diagnostic-review.json",
                   "d9255719d89a7ccf3bd99e05586375e6b9c89707916f75e760b4bd442ebbc518"),
    "runner": (BASE / "v2946-role-review.py",
               "e8658c3ed3745b7937188dd2ea4666a88a52a7846d5399dfc5fc7eb2c63fcceb"),
    "attestation": (LIVE / "host-observed-attestation.json",
                    "c34d982cde8578292505465559012d43e4f0a8df4970bb3834f1e47bf1d5f5f7"),
}


@pytest.fixture
def exact_pins(monkeypatch):
    if not all(path.is_file() for path, _ in EXACT_PINS.values()):
        pytest.skip("Retained v2946 owner artifacts are not available")
    monkeypatch.chdir(ROOT)
    return EXACT_PINS.copy()


def _must_not_run(_):
    pytest.fail("Unauthorized reconstruction reached the exclusive callback")


def test_candidate_manifest_cannot_authorize_operator_reconstruction(tmp_path):
    (tmp_path / "segment_selection.json").write_text(json.dumps({
        "operatorPins": {name: [str(path), digest] for name, (path, digest) in EXACT_PINS.items()},
        "reconstructionAuthorized": True,
    }))
    with pytest.raises(ValueError, match="out-of-band"):
        entry.attempt_operator_raw_reconstruction(
            workspace=tmp_path, run_reconstruction_exclusive=_must_not_run,
        )


@pytest.mark.parametrize("name", tuple(EXACT_PINS))
def test_operator_reconstruction_rejects_replaced_bytes(tmp_path, exact_pins, name):
    path, digest = exact_pins[name]
    changed = tmp_path / path.name
    changed.write_bytes(path.read_bytes() + b"\n")
    exact_pins[name] = changed, digest
    with pytest.raises(ValueError, match=f"pin mismatch: {name}"):
        entry.attempt_operator_raw_reconstruction(
            workspace=tmp_path / "out", operator_pins=exact_pins,
            run_reconstruction_exclusive=_must_not_run,
        )
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("verdict", ["not_observed", "unknown"])
def test_operator_reconstruction_rejects_negative_review(tmp_path, exact_pins, verdict):
    path, _ = exact_pins["diagnostic"]
    diagnostic = json.loads(path.read_bytes())
    diagnostic["visualReview"]["qualitativeJudgments"]["completion_observed"] = verdict
    changed = tmp_path / path.name
    changed.write_text(json.dumps(diagnostic))
    exact_pins["diagnostic"] = changed, hashlib.sha256(changed.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="failed, unclear"):
        entry.attempt_operator_raw_reconstruction(
            workspace=tmp_path / "out", operator_pins=exact_pins,
            run_reconstruction_exclusive=_must_not_run,
        )


@pytest.mark.parametrize(("name", "reason"), [
    ("contract", "different source, clock, contract or phase"),
    ("runner", "does not bind"),
    ("diagnostic", "does not bind"),
    ("attestation", "does not bind"),
])
def test_operator_reconstruction_rejects_foreign_evidence_even_when_rehashed(
    tmp_path, exact_pins, name, reason,
):
    path, _ = exact_pins[name]
    changed = tmp_path / path.name
    if name == "contract":
        payload = json.loads(path.read_bytes())
        payload["groundContactMode"] = "unknown"
        changed.write_text(json.dumps(payload))
    elif name == "attestation":
        payload = json.loads(path.read_bytes())
        payload["processExitCode"] = 1
        changed.write_text(json.dumps(payload))
    else:
        changed.write_bytes(path.read_bytes() + b"\n")
    exact_pins[name] = changed, hashlib.sha256(changed.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match=reason):
        entry.attempt_operator_raw_reconstruction(
            workspace=tmp_path / "out", operator_pins=exact_pins,
            run_reconstruction_exclusive=_must_not_run,
        )


@pytest.mark.parametrize("raw_passed", [False, True])
def test_operator_raw_gate_never_returns_a_generation_result(tmp_path, exact_pins, monkeypatch, raw_passed):
    workspace = tmp_path / "out"

    def generation(request, *, raw_motion_validator, run_reconstruction_exclusive):
        assert request.source_foot_support_evidence is None
        raw_path = workspace / "raw.json"
        raw_path.write_text("invalid raw motion")
        raw_motion_validator(raw_path)
        pytest.fail("The raw validator returned control to generation")

    monkeypatch.setattr(entry.motion, "run_generation_pipeline", generation)
    if raw_passed:
        monkeypatch.setattr(entry.motion, "evaluate_raw_reconstruction_motion_gate",
                            lambda *args, **kwargs: {"passed": True})

    def attempt():
        return entry.attempt_operator_raw_reconstruction(
            workspace=workspace, operator_pins=exact_pins, run_reconstruction_exclusive=_must_not_run,
        )

    if raw_passed:
        assert attempt()["rawMotionGatePassed"] is True
    else:
        with pytest.raises(entry.motion.RawMotionRejected):
            attempt()
    receipt = json.loads((workspace / "raw-boundary.json").read_bytes())
    assert receipt["rawMotionGate"]["passed"] is raw_passed
    assert receipt["finalApproval"] is False


def test_exact_operator_reconstruction_reaches_exclusive_callback_on_cpu(tmp_path, exact_pins):
    class CpuStop(Exception):
        pass

    calls = []

    def exclusive(operation):
        assert callable(operation)
        calls.append(operation)
        raise CpuStop  # Do not invoke GVHMR.

    workspace = tmp_path / "out"
    with pytest.raises(CpuStop):
        entry.attempt_operator_raw_reconstruction(
            workspace=workspace, operator_pins=exact_pins, body_model_root=tmp_path,
            run_reconstruction_exclusive=exclusive,
        )
    assert len(calls) == 1
    receipt = json.loads((workspace / "operator-entry.json").read_bytes())
    assert receipt["numericalPhasePassed"] is False
    assert receipt["anatomicalIdentityEstablished"] is False
    assert receipt["contactEstablished"] is False
    assert receipt["finalApproval"] is False
    assert not (workspace / "raw-boundary.json").exists()
    assert not list(workspace.rglob("generation_checkpoint.json"))
