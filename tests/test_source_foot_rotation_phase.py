import hashlib
import json
import math

import pytest

from exercise_motion_pkg.bake_and_rank import (
    dominant_observable_motion_phase_track,
    materialized_observable_motion_spec_metrics,
    phase_track_has_return,
    source_foot_orientation_phase_tracks,
)


def _source_fixture(angles, *, confidence=0.9, digest="a" * 64, origin=0.0):
    times = [index / 10 for index in range(len(angles))]
    pose = {
        "sourceTimeOriginSec": origin,
        "frames": [
            {"timeSec": time, "sourceTimeSec": origin + time, "joints": {}}
            for time in times
        ],
    }
    patch = {
        "available": True,
        "sourceVideoSha256": digest,
        "sourceTimeBasis": "absolute_source_video",
        "sourceTimeOriginSec": origin,
        "feet": {"left": {"rayObservations": [
            {"sourceTimeSec": origin + time,
             "ankleToToeImageRay": [math.cos(angle), math.sin(angle)],
             "confidence": confidence}
            for time, angle in zip(times, angles)
        ]}},
    }
    return pose, {"sourceVideoSha256": digest, "footPatchEvidence": patch}


def _angles_with_return():
    return [0.02 * math.sin(2 * math.pi * index / 15) for index in range(16)]


def test_measured_foot_orientation_can_supply_generic_distal_phase_and_amplitude():
    pose, evidence = _source_fixture(_angles_with_return())
    tracks = source_foot_orientation_phase_tracks(pose, evidence)
    assert "left" in tracks
    assert tracks["left"]["unit"] == "aspect_corrected_image_plane_radian"
    assert tracks["left"]["rangeRatio"] > 0.0

    spec = {
        "primaryMovingRegions": ["feet"], "referenceRegions": ["knees"],
        "primaryAxis": "vertical", "motionPattern": "distal_limb_vertical",
    }
    phase = dominant_observable_motion_phase_track(
        pose["frames"], spec=spec, body_span=1.0, foot_orientation_tracks=tracks,
    )
    assert phase["selection"] == "observable_source_foot_orientation"
    assert phase["motionUnit"] == "aspect_corrected_image_plane_radian"
    assert phase_track_has_return(phase["values"])

    metrics = materialized_observable_motion_spec_metrics(
        pose["frames"], spec=spec, body_span=1.0, foot_orientation_tracks=tracks,
    )
    assert metrics["footOrientationRangeRatio"] == pytest.approx(tracks["left"]["rangeRatio"])
    assert metrics["footOrientationRangeUnit"] == "fraction_of_pi_aspect_corrected_image_plane_radian"


@pytest.mark.parametrize("confidence,digest,origin", [
    (0.79, "a" * 64, 0.0), (0.9, "b" * 64, 0.0), (0.9, "a" * 64, 1.0),
])
def test_uncertain_or_unbound_rays_fall_back_without_a_foot_track(confidence, digest, origin):
    pose, evidence = _source_fixture(_angles_with_return(), confidence=confidence)
    evidence["sourceVideoSha256"] = "a" * 64
    evidence["footPatchEvidence"]["sourceVideoSha256"] = digest
    evidence["footPatchEvidence"]["sourceTimeOriginSec"] = origin
    assert source_foot_orientation_phase_tracks(pose, evidence) == {}


def test_one_way_foot_rotation_has_amplitude_but_no_return_phase():
    angles = [index * 0.005 for index in range(16)]
    pose, evidence = _source_fixture(angles)
    tracks = source_foot_orientation_phase_tracks(pose, evidence)
    assert tracks["left"]["rangeRatio"] > 0.0
    spec = {"primaryMovingRegions": ["feet"], "referenceRegions": ["knees"],
            "primaryAxis": "vertical", "motionPattern": "distal_limb_vertical"}
    phase = dominant_observable_motion_phase_track(
        pose["frames"], spec=spec, body_span=1.0, foot_orientation_tracks=tracks,
    )
    assert phase is not None
    assert not phase_track_has_return(phase["values"])


def test_static_rays_do_not_create_observable_amplitude_or_phase_track():
    pose, evidence = _source_fixture([0.1] * 16)
    tracks = source_foot_orientation_phase_tracks(pose, evidence)
    assert tracks["left"]["rangeRatio"] == pytest.approx(0.0)
    spec = {"primaryMovingRegions": ["feet"], "referenceRegions": ["knees"],
            "primaryAxis": "vertical", "motionPattern": "distal_limb_vertical"}
    assert dominant_observable_motion_phase_track(
        pose["frames"], spec=spec, body_span=1.0, foot_orientation_tracks=tracks,
    ) is None


@pytest.mark.parametrize("missing", [2, 3])
def test_native_gap_limit_uses_clock_interval_not_float_roundoff(missing):
    pose, evidence = _source_fixture(_angles_with_return())
    rays = evidence["footPatchEvidence"]["feet"]["left"]["rayObservations"]
    # This three-interval gap at 10 fps rounds above three median intervals.
    del rays[2:2 + missing]
    assert bool(source_foot_orientation_phase_tracks(pose, evidence)) == (missing == 2)


def test_runtime_pose_association_token_preserves_persisted_foot_binding():
    from exercise_motion_pkg.pose_fidelity import (
        _SOURCE_PHASE_ASSOCIATION_AUTHORITY,
        _SOURCE_PHASE_ASSOCIATION_KEY,
        _canonical_source_pose_sha256,
    )

    pose, _ = _source_fixture(_angles_with_return())
    expected = _canonical_source_pose_sha256(pose)
    pose["frames"][0][_SOURCE_PHASE_ASSOCIATION_KEY] = _SOURCE_PHASE_ASSOCIATION_AUTHORITY
    assert _canonical_source_pose_sha256(pose) == expected
    pose["frames"][0][_SOURCE_PHASE_ASSOCIATION_KEY] = "forged"
    assert _canonical_source_pose_sha256(pose) != expected


def test_connected_phase_refresh_pin_survives_relocation_but_rejects_changed_evidence(tmp_path):
    from exercise_motion_pkg.bake_and_rank import (
        _connected_refreshed_phase_metrics,
        canonical_json_text,
    )

    content = {"sourceVideoSha256": "a" * 64, "passed": True}
    digest = hashlib.sha256(canonical_json_text(content).encode()).hexdigest()
    segment = tmp_path / "input" / "selected_segment.mp4"
    phase = tmp_path / "segment_detection" / "exact_source_phase_validation.json"
    phase.parent.mkdir()
    manifest = {
        "selectedSegmentPath": str(segment),
        "connectedExactCutReview": {"refreshedPhaseMetricsSha256": digest},
    }
    relocated = {**content, "sourceVideoPath": str(segment),
                 "sourcePoseReferencePath": str(phase.with_name("exact_source_pose_reference.json"))}
    phase.write_text(json.dumps({"metrics": relocated}), encoding="utf-8")
    assert _connected_refreshed_phase_metrics(manifest) == relocated
    phase.write_text(json.dumps({"metrics": {**relocated, "sourceVideoSha256": "b" * 64}}),
                     encoding="utf-8")
    with pytest.raises(ValueError, match="connected_refreshed_phase_changed"):
        _connected_refreshed_phase_metrics(manifest)
