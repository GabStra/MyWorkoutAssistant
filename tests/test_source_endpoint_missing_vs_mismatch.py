from exercise_motion_pkg.source_observability import source_foot_endpoint_readiness


def _evidence(observation):
    patch = {"endpointEvidencePolicyVersion": 1, "sourceVideoSha256": "a" * 64,
             "feet": {"left": {"rayObservations": [{}]}, "right": {"rayObservations": [{}]}}}
    evidence = {"footPatchEvidence": patch}
    if observation is not None:
        evidence["bodySupportObservation"] = observation
    return evidence


def test_a_missing_observation_is_reported_as_missing_not_as_a_video_mismatch():
    sides = source_foot_endpoint_readiness(_evidence(None))["sides"]
    assert {row["reason"] for row in sides.values()} == {"source_endpoint_observation_missing"}
    assert source_foot_endpoint_readiness(_evidence({}))["passed"] is False


def test_a_review_of_another_video_is_still_a_mismatch():
    readiness = source_foot_endpoint_readiness(_evidence({"sourceVideoSha256": "b" * 64}))
    assert {row["reason"] for row in readiness["sides"].values()} == {"source_video_mismatch"}
