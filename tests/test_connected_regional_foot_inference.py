import copy
import json
from pathlib import Path

import numpy as np
import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.inferred_foot_support import (
    fit_inferred_foot_support,
    infer_foot_material_support,
    native_support_region_height,
    regional_heel_clearance_gate,
)
from exercise_motion_pkg.source_frame_clock import (
    load_verified_source_frame_clock,
    source_frame_clock_path_for_video,
    verified_review_frame_rows,
)
from exercise_motion_pkg.source_support_stage import (
    _connected_forefoot_prior,
    source_foot_reconstruction_hypotheses,
)


@pytest.mark.parametrize("binding", [
    "sourceVideoSha256", "exerciseMotionContractSha256", "connectedReviewSha256", "clockSha256",
])
def test_regional_review_rejects_wrong_or_missing_binding(binding):
    clearance = {
        "authority": "connected_exact_cut_review", "selectedSegmentSha256": "source",
        "exerciseMotionContractSha256": "contract",
        "connectedExactCutReviewEvidence": {
            "sourceContactPolicy": "inferred_only", "reviewReceiptSha256": "review",
        },
    }
    rows = [{"clockSha256": "clock"}] * 5
    review = {
        "schemaVersion": 1, "sourceVideoSha256": "source", "connectedReviewSha256": "review",
        "exerciseMotionContractSha256": "contract", "clockSha256": "clock",
        "side": "right", "supportRegion": "forefoot", "supportAuthority": "inferred",
        "firstFrame": 1, "lastFrame": 3, "heelClearanceFrames": [1, 3],
        "heelClearanceAuthority": "visible_raised_heel",
    }
    assert _connected_forefoot_prior(review, clearance, rows) == ("right", 1, 3)
    assert _connected_forefoot_prior({**review, binding: "wrong"}, clearance, rows) is None
    del review[binding]
    assert _connected_forefoot_prior(review, clearance, rows) is None


def test_forefoot_gauge_does_not_use_lower_heel():
    vertices = np.array([[[-1., 0., -1.], [-1., 0., 1.], [2., .3, -1.], [2., .3, 1.]]])
    triangles = np.array([[0, 1, 2], [1, 3, 2]])
    ankles, feet, axes = np.array([[0., 0., 0.]]), np.array([[1., 0., 0.]]), np.array([[0., 0., 1.]])
    assert native_support_region_height(vertices, triangles, ankles, feet, axes, 0, "forefoot") == pytest.approx(.2)
    assert native_support_region_height(vertices, triangles, ankles, feet, axes, 0, "heel") == pytest.approx(0.)


def test_retained_connected_cut_only_admits_reviewed_near_foot_and_excludes_airborne(monkeypatch):
    root = Path(__file__).resolve().parents[1] / ".scratch/calf-rack-v2872-host"
    workspace = next(root.glob("barbell*"), None)
    if workspace is None:
        pytest.skip("Retained connected calf is not installed")
    video = workspace / "input/selected_segment.mp4"
    raw = workspace / "raw/motion.raw.json"
    contract = json.loads((workspace / "segment_detection/segment_selection.json").read_bytes())[
        "exerciseMotionContract"]
    original = json.loads((root / "v2878-support-review/support-preflight.json").read_bytes())["evidence"]
    evidence = {k: original[k] for k in (
        "sourceVideoSha256", "sourcePoseSupportEvidencePolicyVersion",
        "sourcePoseSupportContractFingerprint", "footPatchEvidence",
    )}
    for foot in evidence["footPatchEvidence"]["feet"].values():
        foot["states"] = ["unknown"] * len(foot["states"])
    clearance = bake.source_selection_clearance_for_workspace(
        workspace, required=True, expected_exercise_name=contract["exerciseName"], expected_contract=contract)
    clock = load_verified_source_frame_clock(source_frame_clock_path_for_video(video), expected_video_path=video)
    row, = verified_review_frame_rows(clock, expected_video_path=video, frame_ordinals=[32])
    evidence["connectedRegionalFootReview"] = {
        "schemaVersion": 1, "sourceVideoSha256": clearance["selectedSegmentSha256"],
        "exerciseMotionContractSha256": clearance["exerciseMotionContractSha256"],
        "connectedReviewSha256": clearance["connectedExactCutReviewEvidence"]["reviewReceiptSha256"],
        "clockSha256": row["clockSha256"], "side": "left", "supportRegion": "forefoot",
        "supportAuthority": "inferred", "heelClearanceAuthority": "visible_raised_heel",
        "firstFrame": 32, "lastFrame": 49, "heelClearanceFrames": [32, 49],
    }
    prior = source_foot_reconstruction_hypotheses(workspace, video, contract, evidence)
    assert prior["feet"]["right"]["identityBasis"] == "unresolved"
    inference = infer_foot_material_support(workspace, video, contract, evidence, prior, raw)
    assert inference["samples"]["right"] == []
    assert inference["unresolvedFoot"] == "right"
    assert not inference["sourceApproval"]
    assert {s["regionRole"] for s in inference["samples"]["left"]} == {"forefoot"}
    assert 40 in {s["selectedFrameIndex"] for s in inference["samples"]["left"]}
    cleaned = json.loads((workspace / "cleaned/motion.cleaned.json").read_bytes())
    mapping = cleaned["metadata"]["sourceTimelineMapping"]
    payload = {"frames": cleaned["frames"], "exerciseMotionContract": contract,
               "sourcePoseCameraReference": {"sourceTimelineMapping": mapping}}
    fit_evidence = {**evidence, "inferredFootMaterialSupport": inference}
    fit_keys = fit_inferred_foot_support(payload, fit_evidence)
    assert set(fit_keys) == {"left"}
    assert all(key["regionRole"] == "forefoot" for key in fit_keys["left"].values())
    from exercise_motion_pkg import foot_geometry

    def sample_clearance(_payload, cursors):
        assert cursors == [32, 49]  # 49 independently constrains clearance, but has no support ray.
        return None, None, {"left": {"heel": np.array([[0., .05, 0.], [0., 0., 0.]]),
                                     "toe": np.zeros((2, 3))}}

    monkeypatch.setattr(foot_geometry, "sample_projected_shoe_geometry", sample_clearance)
    gate = regional_heel_clearance_gate({
        **payload, "sourceFootSupportEvidence": fit_evidence, "renderFloorY": 0.,
    })
    assert gate["rejectionReasons"] == ["regional_visible_heel_not_clear_on_playback"]
    assert not fit_inferred_foot_support({**payload, "exerciseMotionContract": None}, fit_evidence)
    wrong_clock = copy.deepcopy(payload)
    wrong_clock["sourcePoseCameraReference"]["sourceTimelineMapping"]["selectedFrameLineage"][0][
        "parentSourceFrameIndex"] -= 1
    assert not fit_inferred_foot_support(wrong_clock, fit_evidence)

    evidence["footPatchEvidence"]["feet"]["left"]["states"][40] = "airborne"
    excluded = source_foot_reconstruction_hypotheses(workspace, video, contract, evidence)
    assert any(window["hypothesis"] == "support_prior_excluded"
               for window in excluded["feet"]["left"]["windows"])
    updated = infer_foot_material_support(workspace, video, contract, evidence, excluded, raw)
    assert 40 not in {s["selectedFrameIndex"] for s in updated["samples"]["left"]}
    missing = copy.deepcopy(evidence)
    missing["footPatchEvidence"]["feet"]["left"]["rayObservations"] = []
    assert source_foot_reconstruction_hypotheses(workspace, video, contract, missing) is None
