from copy import deepcopy

from exercise_motion_pkg.source_pose_association import associate_source_pose_frames


def frames(left, right):
    return [{"sourceTimeSec": i * .1,
             "joints": {"left_ankle": [l, .5, 0.], "right_ankle": [r, .5, 0.]},
             "jointConfidence": {"left_ankle": .98, "right_ankle": .99}}
            for i, (l, r) in enumerate(zip(left, right))]


def test_isolated_and_endpoint_swaps_preserve_raw_observations():
    raw = frames([.2, .2, .8, .2, .2, .8], [.8, .8, .2, .8, .8, .2])
    before = deepcopy(raw)
    result = associate_source_pose_frames(raw)
    assert raw == before
    for i in (2, 5):
        assert result[i]["joints"]["left_ankle"] == [.2, .5, 0.]
        assert result[i]["jointConfidence"]["left_ankle"] == .99
        assert result[i]["detectorJoints"] == raw[i]["joints"]
        assert result[i]["bilateralAssociation"]["pairs"]["ankle"]["status"] == "inferred_swap"
    assert associate_source_pose_frames(result) == result


def test_true_crossover_follows_velocity_not_screen_order():
    raw = frames([.2, .3, .4, .5, .6, .7], [.8, .7, .6, .5, .4, .3])
    result = associate_source_pose_frames(raw)
    assert [f["joints"] for f in result] == [f["joints"] for f in raw]
    assert not any(f["bilateralAssociation"]["pairs"]["ankle"]["status"] == "inferred_swap"
                   for f in result)


def test_ambiguous_jump_withholds_locator_not_fabricates_position():
    raw = frames([.2, .2, .65], [.8, .8, .35])
    result = associate_source_pose_frames(raw)
    assert result[-1]["bilateralAssociation"]["pairs"]["ankle"]["status"] == "unknown"
    assert result[-1]["joints"] == {}
    assert result[-1]["detectorJoints"] == raw[-1]["joints"]


def test_occlusion_or_time_gap_does_not_authorize_swap():
    for gap in (False, True):
        raw = frames([.2, .2, .8], [.8, .8, .2])
        if gap:
            raw[-1]["sourceTimeSec"] = 2.
        else:
            raw[1]["jointConfidence"]["left_ankle"] = .1
        result = associate_source_pose_frames(raw)
        assert result[-1]["joints"] == raw[-1]["joints"]
        assert result[-1]["bilateralAssociation"]["pairs"]["ankle"]["status"] != "inferred_swap"


def test_conversion_cache_roundtrip_retains_raw_identity_and_association():
    from exercise_motion_pkg import bake_and_rank as bake
    raw = frames([.2, .2, .8, .2], [.8, .8, .2, .8])
    for frame in raw:
        frame["joints"].update(left_hip=[.4, .3, 0.], right_hip=[.6, .3, 0.])
        frame["jointConfidence"].update(left_hip=.9, right_hip=.9)
    measurement = {"sourcePosePayload": {"frames": raw, "coordinateSpace": "normalized_image_xy"},
                   "measurementIdentity": {"posePrefilter": {}}, "sourceVideoSha256": "bound-source"}
    window = bake.DetectionWindow(index=0, start_seconds=0., end_seconds=.4)
    converted = bake.source_pose_skeleton_payload_for_window(
        bake.source_pose_prefilter_payload_from_pose_measurement(measurement),
        candidate_window=window)
    measurement["sourcePosePayload"] = converted
    rebuilt = bake.source_pose_prefilter_payload_from_pose_measurement(measurement)
    assert rebuilt["sourcePoseMeasurementEvidence"]["videoSha256"] == "bound-source"
    again = bake.source_pose_skeleton_payload_for_window(rebuilt, candidate_window=window)
    assert again["frames"] == converted["frames"]
    assert again["frames"][2]["detectorJoints"]["left_ankle"] == raw[2]["joints"]["left_ankle"]
    # A downstream independent audit can withhold or recover a joint. Reusing
    # raw detector provenance must not undo that decision.
    converted["sourcePoseEvidenceAudit"] = {"events": [
        {"sourceTimeSec": converted["frames"][2]["sourceTimeSec"],
         "joints": ["left_ankle", "right_ankle"], "status": "unknown"}]}
    converted["frames"][2]["joints"].pop("left_ankle")
    converted["frames"][2]["joints"]["right_ankle"] = [.77, .5, 0.]
    rebuilt = bake.source_pose_prefilter_payload_from_pose_measurement(measurement)
    points = rebuilt["dominantPoseSamples"][2]["keypoints"]
    assert "left_ankle" not in points
    assert points["right_ankle"][:2] == [.77, .5]
    assert rebuilt["sourcePoseMeasurementEvidence"]["independentEvidenceAudit"] == converted["sourcePoseEvidenceAudit"]
