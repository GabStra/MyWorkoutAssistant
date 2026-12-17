from __future__ import annotations

from exercise_motion_pkg import kinematic_cut


def _pose() -> dict[str, list[float]]:
    return {
        "nose": [0.5, 0.3, 0.9],
        "left_shoulder": [0.44, 0.4, 0.9],
        "right_shoulder": [0.56, 0.4, 0.9],
        "left_elbow": [0.42, 0.5, 0.9],
        "right_elbow": [0.58, 0.5, 0.9],
        "left_wrist": [0.43, 0.58, 0.9],
        "right_wrist": [0.57, 0.58, 0.9],
        "left_hip": [0.46, 0.65, 0.9],
        "right_hip": [0.54, 0.65, 0.9],
        "left_knee": [0.46, 0.8, 0.9],
        "right_knee": [0.54, 0.8, 0.9],
        "left_ankle": [0.46, 0.93, 0.9],
        "right_ankle": [0.54, 0.93, 0.9],
    }


def test_alternating_pair_needs_both_arms_and_observed_transition():
    samples = [
        {"timeSeconds": index * .2, "confidence": .9, "keypoints": _pose()}
        for index in range(45)
    ]

    def proposals():
        frames = kinematic_cut.parse_dominant_pose_samples(samples)
        return list(kinematic_cut._observed_alternating_flexions(
            frames, {"primaryMovingRegions": ["elbows"]}))

    for sample in samples[8:15] + samples[25:32]:
        sample["keypoints"]["left_wrist"] = [.45, .43, .9]
    assert not proposals()
    for sample in samples[25:32]:
        sample["keypoints"] = _pose()
        sample["keypoints"]["right_wrist"] = [.55, .43, .9]
    pair, = proposals()
    first, second = pair.stats["completeMemberIntervals"]
    assert first["endSeconds"] == second["startSeconds"]
    assert first["peakSeconds"] < first["endSeconds"] < second["peakSeconds"]
    del samples[20]["keypoints"]["left_wrist"]
    assert not proposals()


def test_fractional_video_cadence_and_clear_bottom_crop():
    from exercise_motion_pkg.pose_prefilter import (
        BasicVideoMetadata, PosePrefilterSettings, pose_sample_frame_step, required_feet_cropped)
    for fps in (24000 / 1001, 30000 / 1001, 24., 30.):
        step = pose_sample_frame_step(BasicVideoMetadata(fps, 500, 640, 480),
                                      settings=PosePrefilterSettings(sample_fps=2.))
        assert 0.4 < step / fps <= .5
    support = {"groundContactMode": "continuous"}
    samples = [dict(keypoints={}, bbox=[0., 0., 1., .99]) for _ in range(10)]
    payload = dict(dominantPoseSamples=samples)
    assert required_feet_cropped(payload, support)
    assert not required_feet_cropped(payload, {})
    samples[-1]["keypoints"] = {"right_ankle": [.4, .9, .88]}
    assert not required_feet_cropped(payload, support)


def test_parent_and_cycle_share_a_bounded_allowance():
    from exercise_motion_pkg.fit_runtime import candidate_fit_session, fund_dependent_cycle_fit
    frames = [{}] * 115
    with candidate_fit_session() as session:
        session.previously_spent = 315
        fund_dependent_cycle_fit(frames)
        assert session.remaining() >= 287.5
        ceiling = session.budget_seconds
        fund_dependent_cycle_fit(frames)
        assert session.budget_seconds == ceiling
    with candidate_fit_session(budget_seconds=40) as session:
        fund_dependent_cycle_fit(frames)
        assert session.budget_seconds == 40
