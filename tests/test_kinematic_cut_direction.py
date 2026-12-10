from types import SimpleNamespace

from exercise_motion_pkg import kinematic_cut


def test_approved_both_sides_qualifier_requires_once_pair_proposals(tmp_path, monkeypatch):
    from exercise_motion_pkg import bake_and_rank

    video_path = tmp_path / "source.mp4"
    video_path.write_bytes(b"synthetic source video")
    contract = {
        "completionMode": "return_to_start",
        "playbackMode": "once",
        "variantQualifiers": ["Standing two-handed diagonal movement, performed on both sides."],
    }
    captured = {}

    class ProposalReached(Exception):
        pass

    def capture_plan(**kwargs):
        captured.update(kwargs)
        raise ProposalReached

    monkeypatch.setattr(bake_and_rank, "_video_duration_seconds_or_none", lambda _path: 10.0)
    monkeypatch.setattr(bake_and_rank, "build_kinematic_source_cut_plan", capture_plan)

    try:
        bake_and_rank.rank_source_video_cut_candidates_with_caption_images(
            video_path=video_path,
            exercise_name="Synthetic movement",
            candidate_title="synthetic source",
            timeline_window=bake_and_rank.DetectionWindow(0, 0.0, 10.0),
            chunk_estimate=None,
            output_dir=tmp_path / "review",
            frame_count=250,
            caption_images=lambda **_kwargs: "",
            exercise_motion_contract=contract,
        )
    except ProposalReached:
        pass
    else:
        raise AssertionError("source proposal production caller did not reach kinematic planning")

    assert captured["require_complete_pair"] is True
    assert kinematic_cut.contract_requires_distinct_side_coverage(contract) is True


def test_distinct_end_fallback_can_select_second_half_of_cycle(monkeypatch):
    cycle = kinematic_cut.Cycle(0.0, 4.0, 1.0, 4.0, 2.0)
    monkeypatch.setattr(kinematic_cut, "detect_cycles", lambda _: [cycle])
    # The clip starts in the requested end pose, then resets and performs the action.
    monkeypatch.setattr(
        kinematic_cut, "_state_score_at",
        lambda frames, signal, time, constraints: float(
            (time == 2.0) == (constraints == {"handHeight": "shoulder_chest"})
        ),
    )
    proposals = kinematic_cut._distinct_end_state_excursion_proposals(
        [], SimpleNamespace(quality=0.8, explained_variance_ratio=0.9),
        {"startPoseConstraints": {"handHeight": "shoulder_chest"},
         "endPoseConstraints": {"handHeight": "above_head"}},
        max_proposals=1,
    )
    assert [(p.start_seconds, p.end_seconds) for p in proposals] == [(2.0, 4.0)]
