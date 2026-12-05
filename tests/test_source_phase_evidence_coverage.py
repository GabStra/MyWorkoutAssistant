"""CPU-only phase-owner controls; pose evidence never grants source admission."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.source_frame_clock import load_verified_source_frame_clock


def _pose(values):
    frames = []
    for index, value in enumerate(values):
        joints = {
            "pelvis": [0., 0., 0.],
            "left_shoulder": [0., 1., 0.],
            "left_wrist": [value, .5, 0.],
            "left_ankle": [0., -1., 0.],
        }
        frames.append({"sourceTimeSec": index / 10., "joints": joints,
                       "jointConfidence": {name: .9 for name in joints}})
    return {"rootJoint": "pelvis", "jointNames": list(frames[0]["joints"]), "frames": frames}


def _run(pose):
    return bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
        pose, exercise_name="", ranking_payload={"exerciseMotionContract": {
            "completionMode": "return_to_start",
            "observableMotionSpec": {
                "primaryMovingRegions": ["upper_limb"], "referenceRegions": ["pelvis"],
                "primaryAxis": "horizontal", "motionPattern": "other",
                "requiresReturnToStart": True, "mustShowFullCycle": True,
            },
        }})


@pytest.mark.parametrize("values,passed", [
    ([0., 1., 2., 3., 3., 2., 1., 0.], True),
    (list(map(float, range(8))), False),
    (list(map(float, reversed(range(8)))), False),
    ([0.] * 8, False),
])
def test_real_phase_owner_timeline(values, passed):
    result = _run(_pose(values))
    assert result["passed"] is passed
    if values == list(map(float, range(8))):
        assert result["reason"] == "source_pose_one_way_partial_repetition_phase"
        assert result["phaseSignalEvidence"]["endpointNoise"] == 0
        assert result["phaseSignalEvidence"]["positionalUncertaintyBound"] is None


@pytest.mark.parametrize("damage", ["missing_middle", "zero", "absent", "nan", "clock"])
def test_real_phase_owner_refuses_uncertain_return(damage):
    pose = _pose([0., 1., 2., 3., 3., 2., 1., 0.])
    if damage == "missing_middle":
        pose["frames"][3]["joints"] = {}
    elif damage == "clock":
        pose["frames"][3]["sourceTimeSec"] = 0.
    else:
        for frame in pose["frames"]:
            frame["jointConfidence"] = (
                {} if damage == "absent" else
                {name: 0. if damage == "zero" else float("nan")
                 for name in frame["joints"]}
            )
    before = copy.deepcopy(pose)
    result = _run(pose)
    assert not result["passed"]
    assert result["phaseEvidenceCoverage"]["resolved"] is False
    assert result["phaseEvidenceCoverage"]["directVisibilityEstablished"] is False
    assert repr(pose) == repr(before)


def test_retained_independent_and_child_controls_do_not_gain_admission(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    audit = root / ".scratch/wood-dissolve-review"
    if not (audit / "trajectory-witness-controls.json").exists():
        pytest.skip("Retained local source evidence is not distributed with unit tests")
    receipt = json.loads((audit / "trajectory-witness-controls.json").read_bytes())
    phase_path = audit / "exact-child-production-review/phase.json"
    assert hashlib.sha256(phase_path.read_bytes()).hexdigest() == receipt["phaseReceiptSha256"]
    phase = json.loads(phase_path.read_bytes())
    handoff = json.loads((audit / "candidate-handoff.json").read_bytes())
    independent = root / (
        ".scratch/goal-contact-continuation/v902-production-replay/"
        "replay-20261119-0455/workspace/barbell-standing-calf-raise")
    pose_path = independent / "segment_detection/exact_source_pose_reference.json"
    fit_path = independent / "fit-beeedd-e3d58bb4f77a-997ea0.json"
    assert hashlib.sha256(pose_path.read_bytes()).hexdigest() == receipt["independentPoseSha256"]
    assert hashlib.sha256(fit_path.read_bytes()).hexdigest() == receipt["independentFitSha256"]
    clocks = [
        load_verified_source_frame_clock((root / handoff["childPath"]).with_suffix(".source_frame_clock.json")),
        load_verified_source_frame_clock(independent / "input/selected_segment.source_frame_clock.json"),
    ]
    sources = [
        (phase["_sourcePoseReference"], {key: phase[key] for key in
                                       ("movementComplexity", "observableMotionSpec")}),
        (json.loads(pose_path.read_bytes())["pose"],
         json.loads(fit_path.read_bytes())["payload"]["exerciseMotionContract"]),
    ]
    for source_index, ((pose, contract), clock) in enumerate(zip(sources, clocks)):
        for frame in pose["frames"]:
            exposure = round(frame["sourceTimeSec"] * clock["outputFps"])
            assert abs(exposure / clock["outputFps"] - frame["sourceTimeSec"]) < 1e-6
            assert clock["frames"][exposure]
        for variant in ("full", "prefix", "missing_middle", "zero"):
            candidate = copy.deepcopy(pose)
            if variant == "prefix":
                candidate["frames"] = candidate["frames"][:len(candidate["frames"]) // 2]
            elif variant == "missing_middle":
                candidate["frames"][len(candidate["frames"]) // 2]["joints"] = {}
            elif variant == "zero":
                for frame in candidate["frames"]:
                    frame["jointConfidence"] = {name: 0. for name in frame.get("jointConfidence", {})}
            result = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
                candidate, exercise_name="", ranking_payload={"exerciseMotionContract": contract})
            assert not result["passed"], (variant, result)
            # Actual production caller, including pose audit and region gating.
            # None explicitly excludes video/landmark inference: this is a
            # retained-payload replay, not fresh exact-video qualification.
            caller = bake.source_pose_phase_completeness_metrics(
                source_pose_payload=copy.deepcopy(candidate), source_video_path=None,
                exercise_name="", ranking_payload={"exerciseMotionContract": contract})
            assert not caller["passed"], (variant, caller)
            if source_index == 0 and variant in ("full", "missing_middle", "zero"):
                # Controlled ablation: the former path had no coverage audit.
                # Demonstrate causality without changing historical receipts.
                with monkeypatch.context() as context:
                    context.setattr(bake, "source_phase_track_evidence_coverage",
                                    lambda *_: {"resolved": True})
                    unguarded = bake.full_repetition_phase_completeness_metrics_from_source_pose_payload(
                        candidate, exercise_name="", ranking_payload={"exerciseMotionContract": contract})
                assert unguarded["passed"], variant


def test_orientation_confidence_is_carried_not_replaced_by_pose_or_floor():
    pose = _pose([0., 1., 2., 3., 3., 2., 1., 0.])
    times = [frame["sourceTimeSec"] for frame in pose["frames"]]
    track = {
        "axisName": "foot_orientation", "values": [0., 1., 2., 3., 3., 2., 1., 0.],
        "sampleFrameIndices": list(range(8)),
        "sourceSampleTimesSec": times, "sourceSampleConfidences": [.85] * 8,
    }
    assert bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]
    track["sourceSampleConfidences"][3] = 0.
    assert not bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]
    track.pop("sourceSampleConfidences")
    track["minimumRayConfidence"] = .8
    assert not bake.source_phase_track_evidence_coverage(pose["frames"], track)["resolved"]
