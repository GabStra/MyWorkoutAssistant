import json
from pathlib import Path

from exercise_motion_pkg import bake_and_rank as bake


def _make_pose_frames(root_xs, knee_ys, count=30):
    frames = []
    for i in range(count):
        rx = float(root_xs[i])
        ky = float(knee_ys[i])
        frames.append({
            "sourceFrameOrdinal": i,
            "sourceTimeSec": i / 30.0,
            "joints": {
                "nose": [rx, 0.15, 0.0],
                "left_shoulder": [rx - 0.05, 0.25, 0.0],
                "right_shoulder": [rx + 0.05, 0.25, 0.0],
                "left_hip": [rx - 0.04, 0.45, 0.0],
                "right_hip": [rx + 0.04, 0.45, 0.0],
                "pelvis": [rx, 0.45, 0.0],
                "left_knee": [0.46, ky, 0.0],
                "right_knee": [0.54, ky, 0.0],
                "left_ankle": [0.46, 0.85, 0.0],
                "right_ankle": [0.54, 0.85, 0.0],
            },
        })
    return frames


def test_refine_return_cycle_cut_bounds_recovers_upright_start_without_truncating_return():
    # Frames 0..4 upright at x=0.50; frame 5 shifts into descent x=0.58; frames 15..24 hold extreme;
    # frames 25..29 return upright to x=0.50. Initial cut (5, 29) fails rootHorizontalPosition (>0.065);
    # bounded refinement shifts start earlier to recover upright (0..29) without dropping return.
    root_xs = (
        [0.50] * 5
        + [0.58, 0.62, 0.68, 0.72, 0.76, 0.80, 0.80, 0.80, 0.75, 0.68]
        + [0.60, 0.55, 0.52, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50]
    )
    knee_ys = [0.65] * len(root_xs)
    frames = _make_pose_frames(root_xs, knee_ys, count=len(root_xs))

    res = bake.refine_return_cycle_cut_bounds(
        frames, start_index=5, end_index=24, max_shift_frames=6, min_preserved_range_ratio=0.85,
    )
    assert res["available"] is True
    assert res["baseline"]["endpointConsistencyPassed"] is False
    assert res["endpointConsistencyPassed"] is True
    assert res["improved"] is True
    assert res["startFrameIndex"] <= 4
    assert root_xs[res["startFrameIndex"]] == 0.50
    assert res["endFrameIndex"] >= 19
    assert res["rootHorizontalDelta"] <= bake.SOURCE_ENDPOINT_RETURN_ROOT_DISPLACEMENT_RATIO_MAX


def test_refine_return_cycle_cut_bounds_never_truncates_interior_excursion():
    # Asymmetric non-returning sequence: shifting start all the way onto the end would collapse excursion,
    # so min_preserved_range_ratio must block degenerate truncation.
    root_xs = [0.40 + 0.02 * i for i in range(25)]
    knee_ys = [0.65] * 25
    frames = _make_pose_frames(root_xs, knee_ys, count=25)
    res = bake.refine_return_cycle_cut_bounds(
        frames, start_index=0, end_index=24, max_shift_frames=10, min_preserved_range_ratio=0.85,
    )
    assert res["available"] is True
    assert res["endpointConsistencyPassed"] is False
    assert (res["endFrameIndex"] - res["startFrameIndex"] + 1) >= 22


def test_cached_nordic_pose_bridges_short_dropouts_via_clock_attachment():
    nordic_pose_cache = Path(
        ".scratch/nordic-fidelity-draft/enkiri-670-846/pose-v3129/pose-cache/"
        "0b803894bf4f70f63498494f9e6cd8f30bd26094a4e5cf3ade4df4559e09b80e.json"
    )
    nordic_cut = Path(".scratch/nordic-fidelity-draft/enkiri-670-846/enkiri-final5lb.mp4")
    if not (nordic_pose_cache.exists() and nordic_cut.exists()):
        return
    pc = json.loads(nordic_pose_cache.read_bytes())
    bound = bake.bind_cached_pose_association_to_verified_clock(
        source_pose_payload=pc["sourcePosePayload"],
        source_video_path=nordic_cut,
        source_video_sha256=pc["measurementIdentity"]["videoSha256"],
    )
    assert bound is not None
    bound_pose, _clock_sha = bound
    res = bake.source_pose_phase_completeness_metrics(
        source_pose_payload=bound_pose,
        source_video_path=nordic_cut,
        exercise_name="Weighted Vest Nordic Curl",
        ranking_payload={
            "movementComplexity": "compound",
            "exerciseMotionContract": {
                "observableMotionSpec": {
                    "primaryMovingRegions": ["knees", "hips"],
                    "referenceRegions": ["feet"],
                    "primaryAxis": "horizontal",
                    "motionPattern": "body_away_from_anchor",
                    "requiresReturnToStart": True,
                    "oneWayPartialIsInvalid": True,
                    "mustShowFullCycle": True,
                },
            },
        },
        pose_sample_count=pc["poseSampleCount"],
    )
    assert res["passed"] is True
    assert res["reason"] == "source_pose_full_repetition_phase_return_detected"


def test_bounded_phase_track_bridges_bilateral_plus_track_on_verified_clock():
    import math
    video_sha = "a" * 64
    clock_sha = "b" * 64
    frames = []
    # Return-to-start triangle signal over 11 frames on verified 30fps clock.
    vals = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 0.8, 0.6, 0.4, 0.2, 0.0]
    for i, v in enumerate(vals):
        frames.append({
            "sourceFrameOrdinal": i,
            "sourceTimeSec": i / 30.0,
            "sourcePtsTicks": i,
            "sourceVideoSha256": video_sha,
            "sourceFrameClockSha256": clock_sha,
            "_verifiedSourcePoseAssociationAuthority": bake._SOURCE_PHASE_ASSOCIATION_AUTHORITY,
            "joints": {
                "left_knee": [0.46, 0.70 - 0.1 * v, 0.0],
                "right_knee": [0.54, 0.70 - 0.1 * v, 0.0],
                "left_ankle": [0.46, 0.85, 0.0],
                "right_ankle": [0.54, 0.85, 0.0],
            },
            "jointConfidence": {
                "left_knee": 0.9,
                "right_knee": 0.9,
                "left_ankle": 0.9,
                "right_ankle": 0.9,
            },
        })
    payload = {
        "sourceVideoSha256": video_sha,
        "sourceFrameClockEvidence": {
            "verified": True,
            "sourceVideoSha256": video_sha,
            "clockSha256": clock_sha,
            "timeBaseSec": 1.0 / 30.0,
            "ptsOriginSec": 0.0,
            "poseTimeOriginSec": 0.0,
            "exposures": [{"ordinal": i, "sourceTimeSec": i / 30.0, "ptsTicks": i} for i in range(len(vals))],
        },
        "frames": frames,
    }
    # Drop 1 interior observation at index 4 (expected linear midpoint (0.6 + 1.0)/2 = 0.8)
    track = {
        "joint": "left_knee+right_knee",
        "referenceJoint": "left_ankle+right_ankle",
        "sampleFrameIndices": [i for i in range(len(vals)) if i != 4],
        "values": [vals[i] for i in range(len(vals)) if i != 4],
    }
    res = bake._bounded_phase_track_on_verified_exposures(payload, frames, track)
    assert res is not None and res["resolved"] is True
    assert math.isclose(res["values"][4], 0.8, abs_tol=1e-6)
    assert res["interpolatedExposureIndices"] == [4]

    # Reject a 4-frame gap (> max_missing=3)
    wide_gap_track = {
        **track,
        "sampleFrameIndices": [i for i in range(len(vals)) if i not in (3, 4, 5, 6)],
        "values": [vals[i] for i in range(len(vals)) if i not in (3, 4, 5, 6)],
    }
    assert bake._bounded_phase_track_on_verified_exposures(payload, frames, wide_gap_track) is None

    # Reject low-confidence observed keypoint when sample omitted
    frames[4]["jointConfidence"]["left_ankle"] = 0.1
    assert bake._bounded_phase_track_on_verified_exposures(payload, frames, track) is None


def test_attempt_parent_return_cycle_cut_refinement_shifts_skewed_start_cut(tmp_path, monkeypatch):
    from types import SimpleNamespace

    parent_video = tmp_path / "parent.mp4"
    parent_video.write_bytes(b"parent")
    ws = tmp_path / "ws"
    (ws / "input").mkdir(parents=True)
    (ws / "segment_detection").mkdir(parents=True)
    selected_seg = ws / "input" / "selected_segment.mp4"
    selected_seg.write_bytes(b"orig")

    # Parent sequence 0..34 at 30fps: 0..4 and 28..34 upright rx=0.50; 6..18 moves to rx=0.72 and back.
    root_xs = [0.50] * 5 + [0.50 + 0.22 * (i - 4) / 10.0 for i in range(5, 15)] + [0.72 - 0.22 * (i - 14) / 14.0 for i in range(15, 29)] + [0.50] * 6
    frames = _make_pose_frames(root_xs, [0.65] * 35, count=35)
    for i, f in enumerate(frames):
        f["sourceTimeSec"] = round(i / 30.0, 6)

    contract = {
        "completionMode": "return_to_start",
        "observableMotionSpec": {"requiresReturnToStart": True},
    }
    initial_validation = {
        "passed": True,
        "sourcePoseEndpointContractValidation": {
            "available": True,
            "passed": False,
            "blockingMismatches": [{"field": "returnEndpointConsistency", "passed": False}],
        },
    }

    monkeypatch.setattr(bake, "read_basic_video_metadata", lambda _p: SimpleNamespace(fps=30.0, frame_count=35, width=640, height=480, duration_seconds=35.0 / 30.0))
    calls = []

    def fake_mat(*, source_path, output_path, start_seconds, end_seconds):
        calls.append((output_path.name, round(start_seconds, 4), round(end_seconds, 4)))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"mat")
        return "trimmed_source_window"

    monkeypatch.setattr(bake, "materialize_source_video_interval", fake_mat)
    monkeypatch.setattr(
        bake,
        "source_video_phase_completeness_metrics",
        lambda **_kw: {"_sourcePoseReference": {"frames": [dict(f) for f in frames]}},
    )
    monkeypatch.setattr(
        bake,
        "validate_exact_source_with_cached_gpu_handoff",
        lambda **_kw: {"passed": True, "sourcePoseEndpointContractValidation": {"available": True, "passed": True}},
    )

    out = bake.attempt_parent_return_cycle_cut_refinement(
        detection_source_video_path=parent_video,
        selected_segment_path=selected_seg,
        start_seconds=9.0 / 30.0,
        end_seconds=32.0 / 30.0,
        exercise_name="Weighted Vest Nordic Curl",
        exercise_motion_contract=contract,
        candidate_workspace=ws,
        caption_images=None,
        exact_phase_validation=initial_validation,
        pad_seconds=0.5,
        max_shift_frames=10,
    )
    assert out is not None
    new_start, new_end, mat_mode, new_val, info = out
    assert mat_mode == "trimmed_source_window"
    assert info["endpointConsistencyPassed"] is True
    assert new_start < (9.0 / 30.0) - 0.05
    assert new_val["sourcePoseEndpointContractValidation"]["passed"] is True
    assert not (ws / "segment_detection" / "_return_cycle_pad.mp4").exists()
