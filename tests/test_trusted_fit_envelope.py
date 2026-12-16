import copy
from types import MappingProxyType

import numpy as np

from exercise_motion_pkg.fit_context import (
    TRUSTED_ENVELOPE_KIND,
    build_trusted_fit_envelope,
    canonical_solver_payload_digest,
    canonical_envelope_digest,
    verify_trusted_fit_envelope,
    VerifiedFitReplayContext,
    trusted_fit_endpoint_targets,
    trusted_fit_floor_payload,
)


def _bound_envelope(source, candidate):
    envelope = {
        "schemaVersion": 1,
        "kind": TRUSTED_ENVELOPE_KIND,
        "sourceDigest": canonical_solver_payload_digest(source),
        "candidateDigest": canonical_solver_payload_digest(candidate),
        "frameClock": {"frameCount": 1, "fps": 30.0, "frameTimesSec": [0.0]},
        "jointNames": ["right_ankle"],
        "floor": {
            "renderFloorY": -0.5,
            "renderFloorSource": "inferred_ground_contact_material_scene_gauge",
            "renderFloorProvenance": {
                "authority": "inferred_scene_placement",
                "observedFloorHeight": False,
            },
        },
        "eligibleEndpointRows": [
            {"frame": 0, "joint": "right_ankle",
             "sourceAnchorId": "right:reviewed-stance:ankle", "xyz": [0.0, 0.0, 0.0]}
        ],
    }
    return envelope, canonical_envelope_digest(envelope)


def _eligibility():
    """Source-fit producer receipt for the single reviewed ankle row."""
    return np.array([[True]], dtype=bool)


def test_trusted_fit_envelope_requires_independently_pinned_digest_and_identities():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {"jointNames": ["right_ankle"], "frames": [{"timeSec": 0.0}]}
    envelope, digest = _bound_envelope(source, candidate)

    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)

    assert failure is None
    assert verified.digest == digest
    assert verified.envelope["eligibleEndpointRows"][0]["sourceAnchorId"] == (
        "right:reviewed-stance:ankle")


def test_trusted_replay_derives_source_authority_before_candidate_overlay(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "nativeFootGeometry": {"origin": "source"},
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    candidate = copy.deepcopy(source)
    envelope, digest = _bound_envelope(source, candidate)
    seen = {}
    authority = {"source": "independent"}

    def prepare(payload):
        seen["source"] = copy.deepcopy(payload["nativeFootGeometry"])
        return authority

    def fit(payload, **kwargs):
        seen["fit"] = copy.deepcopy(payload)
        seen["authority"] = kwargs["_source_endpoint_authority"]
        return candidate, {"applied": False, "reason": "test_stop"}

    monkeypatch.setattr(motion, "prepare_source_native_endpoint_authority", prepare)
    monkeypatch.setattr(motion, "fit_controlled_motion", fit)
    _, report = motion.validate_controlled_motion_candidate(
        source, candidate, trusted_fit_envelope=envelope,
        trusted_fit_envelope_digest=digest,
        _trusted_replay_geometry={"origin": "candidate"})
    assert report["reason"] == "test_stop"
    assert seen["source"] == {"origin": "source"}
    assert seen["fit"]["nativeFootGeometry"] == {"origin": "candidate"}
    assert seen["authority"].values is authority
    assert seen["authority"].source_digest == motion.canonical_solver_input_digest(source)

    seen.clear()
    altered = copy.deepcopy(source)
    altered["frames"][0]["joints"]["right_ankle"][0] = 4.
    _, report = motion.validate_controlled_motion_candidate(
        altered, candidate, trusted_fit_envelope=envelope,
        trusted_fit_envelope_digest=digest)
    assert report["reason"] == "trusted_fit_envelope_source_mismatch"
    assert not seen


def test_trusted_replay_acceptance_checks_original_source_after_overlay(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    candidate = copy.deepcopy(source)
    envelope, digest = _bound_envelope(source, candidate)
    monkeypatch.setattr(motion, "prepare_source_native_endpoint_authority", lambda payload: {"source": "verified"})
    monkeypatch.setattr(motion, "fit_controlled_motion", lambda payload, **kwargs: (
        candidate, {"applied": True, "validationOnly": True}))
    monkeypatch.setattr(motion, "_preserve_immutable_validation_candidate",
                        lambda payload, submitted, validated, report: copy.deepcopy(submitted))
    result, report = motion.validate_controlled_motion_candidate(
        source, candidate, trusted_fit_envelope=envelope,
        trusted_fit_envelope_digest=digest,
        _trusted_replay_geometry={"origin": "candidate"})
    assert report["applied"] is True
    assert report["immutableValidationBinding"]["sourceInputDigest"] == motion.canonical_solver_input_digest(source)
    assert result == candidate


def test_trusted_fit_forwards_prepared_source_authority_to_solver(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    import pytest
    from exercise_motion_pkg import body_support_observation, contact_constraints, controlled_motion, foot_geometry

    monkeypatch.setattr(body_support_observation, "materialize_stationary_sole_support", lambda payload: {})
    monkeypatch.setattr(controlled_motion, "_qualify_toe_only_fit_anchors", lambda evidence: evidence)
    monkeypatch.setattr(contact_constraints, "fit_motion_space_support_evidence_scope", lambda *args: nullcontext())
    monkeypatch.setattr(foot_geometry, "_build_shoe_orientation_context", lambda payload: None)
    monkeypatch.setattr(foot_geometry, "shoe_orientation_context", lambda context: nullcontext())
    seen = {}

    def solver(payload, **kwargs):
        seen.update(kwargs)
        return payload, {"applied": False}

    monkeypatch.setattr(controlled_motion, "_fit_controlled_motion_impl", solver)
    authority = {"source": "verified"}
    prepared = controlled_motion._PreparedSourceEndpointAuthority(
        "source-digest", authority, controlled_motion._SOURCE_ENDPOINT_AUTHORITY_SEAL)
    context = SimpleNamespace(source_digest="source-digest")
    controlled_motion._fit_controlled_motion(
        {}, trusted_fit_context=context, source_endpoint_authority=prepared)
    assert seen["source_endpoint_authority"] is authority
    with pytest.raises(ValueError, match="trusted_fit_source_endpoint_authority_unavailable"):
        controlled_motion._fit_controlled_motion({}, trusted_fit_context=context)
    with pytest.raises(ValueError, match="trusted_fit_source_endpoint_authority_unavailable"):
        controlled_motion._fit_controlled_motion(
            {}, trusted_fit_context=context, source_endpoint_authority=authority)
    with pytest.raises(ValueError, match="trusted_fit_source_endpoint_authority_unavailable"):
        controlled_motion._fit_controlled_motion(
            {}, trusted_fit_context=SimpleNamespace(source_digest="different"),
            source_endpoint_authority=prepared)


def test_retained_replay_without_fit_context_does_not_invent_overlay(monkeypatch):
    from exercise_motion_pkg import controlled_motion as motion

    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    candidate = copy.deepcopy(source)
    envelope, digest = _bound_envelope(source, candidate)
    capture = {"candidatePayload": candidate, "report": {}, "trustedFitEnvelope": envelope}
    seen = {}
    monkeypatch.setattr(motion, "root_travel_authority_from_generation_fit_report", lambda *a, **k: None)

    def validate(payload, submitted, **kwargs):
        seen.update(kwargs)
        return submitted, {"applied": False}

    monkeypatch.setattr(motion, "validate_controlled_motion_candidate", validate)
    _, report = motion.validate_retained_rejected_candidate(
        capture, source, trusted_fit_envelope_digest=digest)
    assert report["applied"] is False
    assert seen["_trusted_replay_geometry"] is None
    assert isinstance(seen["trusted_fit_context"], VerifiedFitReplayContext)


def test_rejects_tamper_even_when_envelope_self_digest_is_recomputed():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {"jointNames": ["right_ankle"], "frames": [{"timeSec": 0.0}]}
    envelope, pinned_digest = _bound_envelope(source, candidate)
    envelope["eligibleEndpointRows"][0]["xyz"][1] = 4.0
    envelope["envelopeDigest"] = canonical_envelope_digest(envelope)

    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=pinned_digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)

    assert verified is None
    assert failure == "trusted_fit_envelope_digest_mismatch"


def test_rejects_wrong_candidate_or_source_binding():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {"jointNames": ["right_ankle"], "frames": [{"timeSec": 0.0}]}
    envelope, digest = _bound_envelope(source, candidate)

    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest, source_digest="f" * 64,
        candidate=candidate)[1] == "trusted_fit_envelope_source_mismatch"
    changed_candidate = copy.deepcopy(candidate)
    changed_candidate["frames"][0]["timeSec"] = 1.0
    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source),
        candidate=changed_candidate)[1] == "trusted_fit_envelope_candidate_mismatch"


def test_retained_replay_rejects_wrong_original_source_before_geometry_overlay():
    from exercise_motion_pkg.controlled_motion import validate_retained_rejected_candidate
    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    candidate = copy.deepcopy(source)
    envelope, digest = _bound_envelope(source, candidate)
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    altered_source = copy.deepcopy(source)
    altered_source["frames"][0]["joints"]["right_ankle"][0] = 9.0
    capture = {
        "candidatePayload": candidate,
        "report": {"fitContext": {
            # This plausible overlay must not replace the original source at
            # the authentication boundary.
            "contextOrigin": "actual_fit", "complete": True,
            "nativeFootGeometry": {"calibrated": "overlay"},
        }},
        "trustedFitEnvelope": envelope,
    }

    _, report = validate_retained_rejected_candidate(
        capture, altered_source, trusted_fit_envelope_digest=digest)

    assert report["reason"] == "trusted_fit_envelope_source_mismatch"


def test_real_serialized_trial_producer_binds_source_candidate_clock_and_targets():
    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    calibrated = copy.deepcopy(source)
    calibrated["renderFloorY"] = -0.5
    calibrated["renderFloorSource"] = "inferred_ground_contact_material_scene_gauge"
    calibrated["renderFloorProvenance"] = {
        "authority": "inferred_scene_placement", "observedFloorHeight": False,
    }
    candidate = copy.deepcopy(calibrated)
    candidate["frames"][0]["supportContactReferenceJoints"] = {
        "right_ankle": [0.1, 0.2, 0.3],
    }
    candidate["frames"][0]["joints"]["right_ankle"] = [0.2, 0.3, 0.4]
    envelope, digest = build_trusted_fit_envelope(
        source, calibrated, candidate,
        fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
        fit_contact_targets=[[[0.1, 0.2, 0.3]]],
        source_anchor_ids=[["right:reviewed-stance:ankle"]],
    )
    assert envelope["eligibleEndpointRows"] == [{
        "frame": 0, "joint": "right_ankle",
        "sourceAnchorId": "right:reviewed-stance:ankle",
        "xyz": [0.1, 0.2, 0.3],
    }]
    assert envelope["frameClock"] == {
        "frameCount": 1, "fps": 30.0, "frameTimesSec": [0.0],
    }
    assert envelope["floor"]["renderFloorY"] == -0.5
    assert envelope["sourceDigest"] == canonical_solver_payload_digest(source)
    assert envelope["calibratedSolverInputDigest"] == (
        canonical_solver_payload_digest(calibrated))
    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source),
        candidate=candidate)[1] is None

    changed_serialized_reference = copy.deepcopy(candidate)
    changed_serialized_reference["frames"][0]["supportContactReferenceJoints"][
        "right_ankle"][1] += 0.02
    try:
        build_trusted_fit_envelope(
            source, calibrated, changed_serialized_reference,
            fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
            fit_contact_targets=[[[0.1, 0.2, 0.3]]],
            source_anchor_ids=[["right:reviewed-stance:ankle"]],
        )
    except ValueError as error:
        assert "serialized support references" in str(error)
    else:
        raise AssertionError("tampered selected-trial target was accepted")

    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest, source_digest="f" * 64,
        candidate=candidate)[1] == "trusted_fit_envelope_source_mismatch"
    wrong_candidate = copy.deepcopy(candidate)
    wrong_candidate["frames"][0]["joints"]["right_ankle"][0] += 0.01
    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source),
        candidate=wrong_candidate)[1] == "trusted_fit_envelope_candidate_mismatch"
    wrong_clock = copy.deepcopy(candidate)
    wrong_clock["frames"][0]["timeSec"] = 1.0 / 30.0
    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source),
        candidate=wrong_clock)[1] == "trusted_fit_envelope_candidate_mismatch"


def test_consumer_merges_only_source_owned_derived_endpoint_without_changing_masks():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, digest = _bound_envelope(source, candidate)
    envelope["eligibleEndpointRows"][0]["xyz"] = [0.1, 0.2, 0.3]
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None

    fit_pins = np.array([[True]])
    observed_pins = np.array([[False]])
    original_masks = fit_pins.copy(), observed_pins.copy()
    targets, floor = trusted_fit_endpoint_targets(
        verified, source_digest=canonical_solver_payload_digest(source),
        candidate=candidate, joint_names=["right_ankle"],
        fit_contact_pinned=fit_pins, joint_contact_pinned=observed_pins,
        fit_contact_targets=np.zeros((1, 1, 3)),
        source_anchor_ids=np.array([["right:reviewed-stance:ankle"]], dtype=object),
        derived_eligibility=np.array([[True]]))
    assert targets[0, 0].tolist() == [0.1, 0.2, 0.3]
    assert floor["renderFloorY"] == -0.5
    assert np.array_equal(fit_pins, original_masks[0])
    assert np.array_equal(observed_pins, original_masks[1])

    tampered = copy.deepcopy(envelope)
    tampered["eligibleEndpointRows"][0]["xyz"][0] = 9.0
    forged_verified = VerifiedFitReplayContext(
        envelope=tampered, digest=digest,
        source_digest=verified.source_digest,
        candidate_digest=verified.candidate_digest)
    try:
        trusted_fit_endpoint_targets(
            forged_verified, source_digest=canonical_solver_payload_digest(source),
            candidate=candidate, joint_names=["right_ankle"],
            fit_contact_pinned=fit_pins, joint_contact_pinned=observed_pins,
            fit_contact_targets=np.zeros((1, 1, 3)),
            source_anchor_ids=np.array([["right:reviewed-stance:ankle"]], dtype=object),
        derived_eligibility=np.array([[True]]))
    except ValueError as error:
        assert str(error) == "trusted_fit_context_binding_mismatch"
    else:
        raise AssertionError("digest-tampered verified context was accepted")


def test_immutable_consumer_uses_authenticated_rows_when_fit_initializer_was_skipped():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, digest = _bound_envelope(source, candidate)
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None

    # Immutable validation does not run the generation initializer. Its empty
    # fit mask must not erase the producer-attested sparse eligibility row.
    observed_pins = np.array([[False]])
    targets, _ = trusted_fit_endpoint_targets(
        verified, source_digest=canonical_solver_payload_digest(source),
        candidate=candidate, joint_names=["right_ankle"],
        fit_contact_pinned=np.array([[False]]),
        joint_contact_pinned=observed_pins,
        fit_contact_targets=np.zeros((1, 1, 3)),
        source_anchor_ids=np.array(
            [["right:reviewed-stance:ankle"]], dtype=object),
        derived_eligibility=_eligibility())
    assert targets[0, 0].tolist() == [0.0, 0.0, 0.0]
    assert not observed_pins.any()

    # A row still needs a source-owned anchor; authentic envelope eligibility
    # cannot authorize a different source endpoint.
    try:
        trusted_fit_endpoint_targets(
            verified, source_digest=canonical_solver_payload_digest(source),
            candidate=candidate, joint_names=["right_ankle"],
            fit_contact_pinned=np.array([[False]]),
            joint_contact_pinned=observed_pins,
            fit_contact_targets=np.zeros((1, 1, 3)),
            source_anchor_ids=np.array([["unowned"]], dtype=object),
            derived_eligibility=_eligibility())
    except ValueError as error:
        assert str(error) == "trusted_fit_context_row_not_source_owned"
    else:
        raise AssertionError("unowned authenticated endpoint row was accepted")


def test_consumer_rejects_wrong_anchor_and_floor_explicit_source_wins():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, _ = _bound_envelope(source, candidate)
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None
    try:
        trusted_fit_endpoint_targets(
            verified, source_digest=canonical_solver_payload_digest(source),
            candidate=candidate, joint_names=["right_ankle"],
            fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
            fit_contact_targets=np.zeros((1, 1, 3)),
            source_anchor_ids=np.array([["other-anchor"]], dtype=object),
            derived_eligibility=_eligibility())
    except ValueError as error:
        assert str(error) == "trusted_fit_context_row_not_source_owned"
    else:
        raise AssertionError("unowned source anchor was accepted")
    source_with_floor = {
        **source, "renderFloorY": 1.25, "renderFloorSource": "explicit_source_floor",
    }
    floor_payload = trusted_fit_floor_payload(source_with_floor, envelope["floor"])
    assert floor_payload["renderFloorY"] == 1.25
    assert floor_payload["renderFloorSource"] == "explicit_source_floor"


def test_same_anchor_is_not_authority_when_source_row_is_ineligible():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, _ = _bound_envelope(source, candidate)
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None

    try:
        trusted_fit_endpoint_targets(
            verified, source_digest=canonical_solver_payload_digest(source),
            candidate=candidate, joint_names=["right_ankle"],
            fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
            fit_contact_targets=np.zeros((1, 1, 3)),
            source_anchor_ids=np.array(
                [["right:reviewed-stance:ankle"]], dtype=object),
            derived_eligibility=np.array([[False]], dtype=bool))
    except ValueError as error:
        assert str(error) == "trusted_fit_context_row_not_source_owned"
    else:
        raise AssertionError("same-anchor ineligible source row was accepted")


def test_trusted_fit_replay_clock_identity_includes_source_and_cycle_fields():
    from exercise_motion_pkg.controlled_motion import _trajectory_fit_clock_digest

    source = {
        "fps": 30.0,
        "frames": [{
            "timeSec": 0.0, "sourceFrameIndex": 10, "sourceTimeSec": 2.0,
            "cycleSourceFrameIndex": 10, "cycleSourceTimeSec": 2.0,
            "inferenceFrameIndex": 3,
        }],
    }
    same = copy.deepcopy(source)
    assert _trajectory_fit_clock_digest(source) == _trajectory_fit_clock_digest(same)

    # Same visible time and anatomical anchor do not authorize a different
    # source sample or inference clock.
    changed = copy.deepcopy(source)
    changed["frames"][0]["sourceFrameIndex"] = 11
    assert _trajectory_fit_clock_digest(source) != _trajectory_fit_clock_digest(changed)
    changed = copy.deepcopy(source)
    changed["frames"][0]["inferenceFrameIndex"] = 4
    assert _trajectory_fit_clock_digest(source) != _trajectory_fit_clock_digest(changed)


def test_gauge_round_trip_places_serialized_fit_endpoint_exactly():
    source = {
        "jointNames": ["right_ankle"], "fps": 30.0,
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    calibrated = copy.deepcopy(source)
    calibrated["renderFloorY"] = -0.5
    calibrated["renderFloorSource"] = "inferred_ground_contact_material_scene_gauge"
    calibrated["renderFloorProvenance"] = {
        "authority": "inferred_scene_placement", "observedFloorHeight": False,
    }
    fit_target = np.array([[[0.773731, 0.0, 0.0]]])
    placement = {
        "version": 1, "rotationVector": [0., 0., 0.],
        "originAfterRotation": [0.0, 0.0, 0.0],
    }
    serialized = copy.deepcopy(calibrated)
    serialized["scenePlacement"] = placement
    serialized["frames"][0]["supportContactReferenceJoints"] = {
        "right_ankle": fit_target[0, 0].tolist(),
    }
    envelope, digest = build_trusted_fit_envelope(
        source, calibrated, serialized,
        fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
        fit_contact_targets=fit_target,
        source_anchor_ids=[["right:reviewed-stance:ankle"]])
    envelope["candidatePoseDigest"] = __import__(
        "exercise_motion_pkg.fit_context", fromlist=["_safe_pose_digest"]
    )._safe_pose_digest(serialized)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=serialized)
    assert failure is None
    targets, _ = trusted_fit_endpoint_targets(
        verified, source_digest=canonical_solver_payload_digest(source),
        candidate=serialized, joint_names=["right_ankle"],
        fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
        fit_contact_targets=np.zeros((1, 1, 3)),
        source_anchor_ids=np.array(
            [["right:reviewed-stance:ankle"]], dtype=object),
        derived_eligibility=np.array([[True]], dtype=bool))
    np.testing.assert_array_equal(targets[0, 0], [0.773731, 0.0, 0.0])


def test_partial_endpoint_merge_preserves_untouched_fit_gauge_row_exactly():
    source = {"frames": [{"timeSec": 0.0}], "jointNames": ["right_ankle", "left_ankle"]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle", "left_ankle"],
        "scenePlacement": {
            "version": 1, "rotationVector": [0., 0., 0.],
            "originAfterRotation": [0.773731, 0., 0.],
        },
        "frames": [{
            "timeSec": 0.0,
            "joints": {"right_ankle": [0., 0., 0.], "left_ankle": [0., 0., 0.]},
        }],
    }
    envelope, _ = _bound_envelope(source, candidate)
    envelope["jointNames"] = ["right_ankle", "left_ankle"]
    envelope["eligibleEndpointRows"][0]["xyz"] = [1.0, 0.0, 0.0]
    envelope["candidatePoseDigest"] = __import__(
        "exercise_motion_pkg.fit_context", fromlist=["_safe_pose_digest"]
    )._safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None

    original_untouched = np.array([[[0.773731, 2.0, 3.0]]])
    fit_targets = np.concatenate((np.zeros((1, 1, 3)), original_untouched), axis=1)
    merged, _ = trusted_fit_endpoint_targets(
        verified, source_digest=canonical_solver_payload_digest(source),
        candidate=candidate, joint_names=["right_ankle", "left_ankle"],
        fit_contact_pinned=[[True, False]], joint_contact_pinned=[[False, False]],
        fit_contact_targets=fit_targets,
        source_anchor_ids=np.array([["right:reviewed-stance:ankle", "unused"]], dtype=object),
        derived_eligibility=np.array([[True, False]], dtype=bool))
    np.testing.assert_array_equal(merged[0, 1], original_untouched[0, 0])
    np.testing.assert_array_equal(merged[0, 0], [1.773731, 0.0, 0.0])


def test_consumer_rejects_duplicate_rows_and_untrusted_floor_provenance():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, _ = _bound_envelope(source, candidate)
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    envelope["eligibleEndpointRows"].append(copy.deepcopy(
        envelope["eligibleEndpointRows"][0]))
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None
    try:
        trusted_fit_endpoint_targets(
            verified, source_digest=canonical_solver_payload_digest(source),
            candidate=candidate, joint_names=["right_ankle"],
            fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
            fit_contact_targets=np.zeros((1, 1, 3)),
            source_anchor_ids=np.array(
                [["right:reviewed-stance:ankle"]], dtype=object),
            derived_eligibility=_eligibility())
    except ValueError as error:
        assert str(error) == "trusted_fit_context_row_malformed"
    else:
        raise AssertionError("duplicate trusted endpoint rows were accepted")

    bad_floor = copy.deepcopy(envelope["floor"])
    bad_floor["renderFloorProvenance"]["authority"] = "candidate_claim"
    try:
        trusted_fit_floor_payload({}, bad_floor)
    except ValueError as error:
        assert str(error) == "trusted_fit_context_floor_provenance_invalid"
    else:
        raise AssertionError("untrusted floor provenance was accepted")


def test_floor_consumer_thaws_nested_immutable_provenance_without_mutating_context():
    source = {"frames": [{"timeSec": 0.0}]}
    candidate = {
        "fps": 30.0, "jointNames": ["right_ankle"],
        "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}],
    }
    envelope, _ = _bound_envelope(source, candidate)
    envelope["floor"]["renderFloorProvenance"]["details"] = {
        "review": ["source-placement"],
    }
    from exercise_motion_pkg.fit_context import _safe_pose_digest
    envelope["candidatePoseDigest"] = _safe_pose_digest(candidate)
    digest = canonical_envelope_digest(envelope)
    verified, failure = verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source), candidate=candidate)
    assert failure is None
    frozen_floor = verified.envelope["floor"]
    before = (
        frozen_floor["renderFloorY"],
        frozen_floor["renderFloorSource"],
        frozen_floor["renderFloorProvenance"]["authority"],
        frozen_floor["renderFloorProvenance"]["details"]["review"],
    )

    thawed_floor = MappingProxyType({
        "renderFloorY": frozen_floor["renderFloorY"],
        "renderFloorSource": frozen_floor["renderFloorSource"],
        "renderFloorProvenance": MappingProxyType({
            "authority": frozen_floor["renderFloorProvenance"]["authority"],
            "observedFloorHeight": frozen_floor["renderFloorProvenance"][
                "observedFloorHeight"],
            "details": MappingProxyType({
                "review": frozen_floor["renderFloorProvenance"]["details"][
                    "review"],
            }),
        }),
    })
    result = trusted_fit_floor_payload({}, thawed_floor)
    assert result["renderFloorY"] == -0.5
    assert result["renderFloorProvenance"]["details"]["review"] == [
        "source-placement"]
    result["renderFloorProvenance"]["details"]["review"].append("local-change")
    assert before[3] == ("source-placement",)
    assert tuple(frozen_floor["renderFloorProvenance"]["details"]["review"]) == before[3]
    assert tuple(verified.envelope["floor"]["renderFloorProvenance"][
        "details"]["review"]) == before[3]



def _floorless_producer_case():
    source = {"jointNames": ["right_ankle"], "fps": 30.0,
              "frames": [{"timeSec": 0.0, "joints": {"right_ankle": [0., 0., 0.]}}]}
    candidate = copy.deepcopy(source)
    candidate["frames"][0]["supportContactReferenceJoints"] = {"right_ankle": [0.1, 0.2, 0.3]}
    candidate["frames"][0]["joints"]["right_ankle"] = [0.2, 0.3, 0.4]
    return source, candidate


def test_floor_independent_envelope_is_explicit_and_replays_without_a_floor():
    source, candidate = _floorless_producer_case()
    kwargs = dict(
        fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
        fit_contact_targets=[[[0.1, 0.2, 0.3]]],
        source_anchor_ids=[["right:reviewed-stance:ankle"]])
    envelope, digest = build_trusted_fit_envelope(
        source, copy.deepcopy(source), candidate, floor_independent=True, **kwargs)
    assert envelope["floor"] == {"renderFloorY": None, "floorIndependent": True}
    assert verify_trusted_fit_envelope(
        envelope, expected_digest=digest,
        source_digest=canonical_solver_payload_digest(source),
        candidate=candidate)[1] is None
    # Replay keeps the payload floor-less; it never invents a plane.
    assert "renderFloorY" not in trusted_fit_floor_payload({}, envelope["floor"]) or (
        trusted_fit_floor_payload({}, envelope["floor"])["renderFloorY"] is None)
    # A floor-less fit that was NOT proven floor-independent stays an unlabeled
    # missing floor (no marker), so floor-requiring replay still fails closed.
    plain, _ = build_trusted_fit_envelope(
        source, copy.deepcopy(source), candidate, **kwargs)
    assert plain["floor"] is None
    try:
        trusted_fit_floor_payload({}, plain["floor"])
    except ValueError as error:
        assert str(error) == "trusted_fit_context_floor_unavailable"
    else:
        raise AssertionError("missing floor accepted without independence proof")


def test_floor_independence_conflicts_with_any_floor():
    source, candidate = _floorless_producer_case()
    kwargs = dict(
        fit_contact_pinned=[[True]], joint_contact_pinned=[[False]],
        fit_contact_targets=[[[0.1, 0.2, 0.3]]],
        source_anchor_ids=[["right:reviewed-stance:ankle"]])
    calibrated = copy.deepcopy(source)
    calibrated["renderFloorY"] = -0.5
    for bad_source, bad_calibrated in ((source, calibrated),
                                       (calibrated, copy.deepcopy(source))):
        try:
            build_trusted_fit_envelope(
                bad_source, bad_calibrated, candidate, floor_independent=True, **kwargs)
        except ValueError as error:
            assert "floor-independent fit carries a floor" in str(error)
        else:
            raise AssertionError("floor-independent envelope accepted a floor")
    for payload in ({"renderFloorY": -0.5},):
        try:
            trusted_fit_floor_payload(
                payload, {"renderFloorY": None, "floorIndependent": True})
        except ValueError as error:
            assert str(error) == "trusted_fit_context_floor_independence_conflict"
        else:
            raise AssertionError("independent floor marker accepted over a real floor")
