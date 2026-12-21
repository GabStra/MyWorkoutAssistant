from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

import exercise_motion_pkg.bake_and_rank as bake_and_rank_module
import exercise_motion_pkg.controlled_motion as controlled_motion_module
from exercise_motion_pkg.sequence_stabilization import pose_digest


def test_immutable_object_binding_separates_motion_from_source_evidence():
    source = {
        "sourceObjectBinding": {"clockSha256": "source-clock"},
        "equipmentConstraints": {
            "handRelationship": "rigid_pair", "distanceMeters": .15,
            "sharedObject": {
                "localContacts": {"left": [-.075, 0., 0.], "right": [.075, 0., 0.]},
                "poses": [{"translation": [0., 0., 0.]}],
            },
        },
    }
    proposal = copy.deepcopy(source)
    proposal["equipmentConstraints"]["sharedObject"]["poses"][0]["translation"][1] = .2
    verify = controlled_motion_module._immutable_candidate_object_binding
    verify(source, proposal)
    for changed in ("spacing", "clock", "contact"):
        changed_proposal = copy.deepcopy(proposal)
        if changed == "spacing":
            changed_proposal["equipmentConstraints"]["distanceMeters"] = .16
        elif changed == "clock":
            changed_proposal["sourceObjectBinding"]["clockSha256"] = "other-clock"
        else:
            changed_proposal["equipmentConstraints"]["sharedObject"]["localContacts"]["left"][1] = .1
        with pytest.raises(ValueError, match="object or inferred support evidence differs"):
            verify(source, changed_proposal)


def test_registered_reference_binds_child_input_not_parent_or_reconstructed_geometry():
    child = {
        'jointNames': ['pelvis', 'neck'], 'loop': {'enabled': True},
        'frames': [
            {'sourceFrameIndex': i, 'sourceTimeSec': i / 30,
             'joints': {'pelvis': [0, 0, 0], 'neck': [0, .5, 0]}}
            for i in (27, 28)
        ],
    }
    record = {
        'schemaVersion': 1, 'kind': 'same_invocation_registered_source_reference',
        'sourceAdmissionEstablished': False, 'jointNames': child['jointNames'],
        'solverInputPayloadDigest': controlled_motion_module.canonical_solver_input_digest(child),
        'sourceClock': [[27, 27 / 30], [28, 28 / 30]],
        'registration': {'cyclic': True},
        'registeredSourceJoints': [[[.1, 0, 0], [.1, .5, 0]], [[.2, 0, 0], [.2, .5, 0]]],
    }
    matches = controlled_motion_module.source_registration_matches_input
    assert matches(json.loads(json.dumps(record)), child)
    shifts = controlled_motion_module.registered_source_frame_translations(record, child)
    assert shifts.tolist() == [[.1, 0, 0], [.2, 0, 0]]
    assert not matches(record, {**child, 'loop': {'enabled': False}})
    assert not matches({**record, 'sourceClock': record['sourceClock'][::-1]}, child)
    record['registeredSourceJoints'][1][1][2] = .01
    assert not matches(record, child)


def test_rejected_fit_report_serializes_numpy_diagnostics(tmp_path):
    import numpy as np

    original = {"frames": [{"joints": {"pelvis": [0., 0., 0.]}}]}
    rejected = {"frames": [{"joints": {"pelvis": [1., 0., 0.]}}]}
    result = bake_and_rank_module.finalize_controlled_motion_result(
        original, rejected,
        {"applied": np.bool_(False), "diagnostic": np.array([1., np.nan])},
        fit_input_pose_digest=pose_digest(original),
        fit_input_source_evidence_digest="source",
    )
    path = tmp_path / "rejected.json"
    bake_and_rank_module.write_json_atomic(path, result)
    persisted = json.loads(path.read_text())
    assert persisted["frames"] == original["frames"]
    assert persisted["controlledMotionFit"]["applied"] is False
    assert persisted["controlledMotionFit"]["diagnostic"] == [1., None]


@pytest.mark.parametrize("changed", [None, "source", "proposal", "output", "missing_source"])
def test_immutable_validation_binding_checked_at_packaging(changed):
    digest = controlled_motion_module.canonical_solver_input_digest
    source = {"frames": [{"sourceFrameIndex": 44}]}
    proposal = {"frames": [{"sourceFrameIndex": 44, "joints": {"pelvis": [0, 0, 0]}}]}
    fitted = copy.deepcopy(proposal)
    report = {"applied": True, "immutableValidationBinding": {
        "sourceInputDigest": digest(source),
        "proposalDigest": digest(proposal),
        "outputDigest": digest(fitted),
        "artifactDigest": controlled_motion_module.immutable_fit_output_digest(fitted),
    }}
    if changed == "source":
        source["frames"][0]["sourceFrameIndex"] += 1
    elif changed == "proposal":
        proposal["frames"][0]["sourceFrameIndex"] += 1
    elif changed == "output":
        fitted["frames"][0]["joints"]["pelvis"][0] += 1
    result = bake_and_rank_module.finalize_controlled_motion_result(
        proposal, fitted, report, fit_input_pose_digest=pose_digest(proposal),
        fit_input_source_evidence_digest="source",
        immutable_source_input_digest=None if changed == "missing_source" else digest(source),
    )
    assert result["controlledMotionFit"]["applied"] is (changed is None)
    assert result["frames"] == proposal["frames"]
    if changed is not None:
        from exercise_motion_pkg.acceptance import selected_fit_receipt_problem

        assert selected_fit_receipt_problem(
            result, controlled_motion_module.CONTROLLED_MOTION_STRATEGY,
        ) == "controlled_motion_fit_receipt_invalid"


def test_immutable_receipt_does_not_follow_source_clock_edit():
    payload = {"frames": [{"sourceFrameIndex": 44, "joints": {"pelvis": [0., 0., 0.]}}]}
    payload["controlledMotionFit"] = {
        "applied": True,
        "validationOnly": True,
        "outputPoseDigest": pose_digest(payload),
        "immutableValidationBinding": {
            "artifactDigest": controlled_motion_module.immutable_fit_output_digest(payload),
        },
    }
    invalidate = controlled_motion_module.invalidate_changed_controlled_motion_receipt
    assert invalidate(payload) is payload
    modified = copy.deepcopy(payload)
    modified["frames"][0]["sourceFrameIndex"] += 1
    assert pose_digest(modified) == pose_digest(payload)
    rejected = invalidate(modified)["controlledMotionFit"]
    assert rejected["applied"] is False
    assert rejected["upstreamFitReceipt"] == payload["controlledMotionFit"]


def test_post_fit_pose_change_preserves_proof_but_cannot_reuse_it():
    from exercise_motion_pkg.acceptance import selected_fit_receipt_problem

    payload = {"frames": [{"joints": {"pelvis": [0., 0., 0.]}}]}
    strategy = controlled_motion_module.CONTROLLED_MOTION_STRATEGY
    payload["controlledMotionFit"] = {
        "applied": True, "strategy": strategy, "outputPoseDigest": pose_digest(payload),
    }
    invalidate = controlled_motion_module.invalidate_changed_controlled_motion_receipt
    assert invalidate(payload) is payload
    changed = copy.deepcopy(payload)
    changed["frames"][0]["joints"]["pelvis"][0] = .01
    result = invalidate(changed)
    assert result["controlledMotionFit"]["upstreamFitReceipt"] == payload["controlledMotionFit"]
    assert changed["controlledMotionFit"]["applied"]
    assert selected_fit_receipt_problem(result, strategy) == "controlled_motion_fit_receipt_invalid"
    assert not controlled_motion_module.can_reuse_controlled_motion(result)
    assert not controlled_motion_module.controlled_motion_fit_raw_fallback(result)


def test_controlled_motion_fit_receipt_captures_actual_working_payload(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_CAPTURE_FIT_RECEIPTS", "1")
    monkeypatch.setattr(
        bake_and_rank_module,
        "constrain_to_source_articulation_envelope",
        lambda source, proposed, **kwargs: (proposed, {"applied": False}),
    )
    fit_calls = []

    def fake_fit(payload, **kwargs):
        fit_calls.append((copy.deepcopy(payload), dict(kwargs)))
        return payload, {"applied": False, "reason": "test_stub"}

    monkeypatch.setattr(controlled_motion_module, "fit_controlled_motion", fake_fit)
    receipt_paths = []
    for variant in ("loop-0-adaptive-baseline", "loop-1-adaptive-baseline"):
        payload = {
            "fps": 30.0,
            "frameCount": 2,
            "jointNames": ["pelvis"],
            "frames": [
                {
                    "timeSec": time_sec,
                    "sourceJoints": {"pelvis": [0.0, 1.0, 0.0]},
                    "joints": {"pelvis": [0.0, 1.0, 0.0]},
                }
                for time_sec in (0.0, 1.0 / 30.0)
            ],
        }
        original = copy.deepcopy(payload)
        result, _ = bake_and_rank_module.constrain_baked_payload_to_source_articulation(
            payload,
            timeout_seconds=12.5,
            fit_input_capture_directory=tmp_path,
            fit_input_variant_identity=variant,
        )

        receipt_reference = result["controlledMotionFit"]["fitInputReceipt"]
        receipt_path = Path(receipt_reference["path"])
        receipt_paths.append(receipt_path)
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        captured_payload, captured_kwargs = fit_calls[-1]

        assert receipt["payload"] == captured_payload
        assert receipt["fitKwargs"] == captured_kwargs == {"timeout_seconds": 12.5}
        assert "controlledArticulationReferenceJoints" in receipt["payload"]["frames"][0]
        assert "controlledArticulationReferenceJoints" not in original["frames"][0]
        assert receipt["solverInputPoseDigest"] == result["controlledMotionFit"]["solverInputPoseDigest"]
        expected_payload_digest = hashlib.sha256(
            json.dumps(captured_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        assert receipt["solverInputPayloadDigest"] == expected_payload_digest
        assert result["controlledMotionFit"]["solverInputPayloadDigest"] == expected_payload_digest
        assert result["controlledMotionFit"]["fitInputPoseDigest"] == pose_digest(result)
        assert result["controlledMotionFit"]["fitInputPoseDigest"] != receipt["solverInputPoseDigest"]
        assert receipt_reference["sha256"] == hashlib.sha256(receipt_path.read_bytes()).hexdigest()

    assert receipt_paths[0] != receipt_paths[1]
    assert len(list(tmp_path.glob("fit-*.json"))) == 2


def test_fit_receipts_preserve_distinct_source_context_for_identical_payloads(tmp_path, monkeypatch):
    monkeypatch.setenv("EXERCISE_MOTION_CAPTURE_FIT_RECEIPTS", "1")
    monkeypatch.setattr(
        bake_and_rank_module, 'constrain_to_source_articulation_envelope',
        lambda source, proposed, **kwargs: (proposed, {'applied': False}))
    monkeypatch.setattr(
        controlled_motion_module, 'fit_controlled_motion',
        lambda payload, **kwargs: (payload, {'applied': False, 'reason': 'test_stub'}))
    payload = {
        'fps': 30., 'frameCount': 2, 'jointNames': ['pelvis'],
        'frames': [{'timeSec': t, 'sourceJoints': {'pelvis': [0., 1., 0.]},
                    'joints': {'pelvis': [0., 1., 0.]}}
                   for t in (0., 1. / 30.)],
    }
    references = []
    source_references = [
        {'name': 'first'}, {'name': 'second'},
        {'name': 'same', 'index': 1}, {'index': 1, 'name': 'same'},
    ]
    for source_reference in source_references:
        result, _ = bake_and_rank_module.constrain_baked_payload_to_source_articulation(
            copy.deepcopy(payload), timeout_seconds=12.5,
            fit_input_capture_directory=tmp_path, fit_input_variant_identity='same-variant',
            source_pose_reference=source_reference)
        references.append(result['controlledMotionFit']['fitInputReceipt'])
    assert references[0]['solverInputPayloadDigest'] == references[1]['solverInputPayloadDigest']
    assert len({reference['path'] for reference in references}) == len(references)
    for source_reference, reference in zip(source_references, references):
        receipt_path = Path(reference['path'])
        assert hashlib.sha256(receipt_path.read_bytes()).hexdigest() == reference['sha256']
        stored_source = json.loads(receipt_path.read_text(encoding='utf-8'))['sourcePoseReference']
        assert list(stored_source.items()) == list(source_reference.items())


@pytest.mark.parametrize('child_interval', [False, True])
def test_rejected_fit_retains_local_candidate_without_publishing_its_geometry(
        tmp_path, monkeypatch, child_interval):
    monkeypatch.setenv("EXERCISE_MOTION_CAPTURE_FIT_RECEIPTS", "1")
    prior_references = []
    monkeypatch.setattr(
        bake_and_rank_module,
        "constrain_to_source_articulation_envelope",
        lambda source, proposed, **kwargs: (proposed, {"applied": False}),
    )

    def fake_fit(payload, **kwargs):
        solver_input = copy.deepcopy(payload)
        if child_interval:
            solver_input['loop'] = {'enabled': True}
            controlled_motion_module._SOURCE_REGISTRATION_CAPTURE.get()({
                'schemaVersion': 1,
                'kind': 'same_invocation_registered_source_reference',
                'solverInputPayloadDigest': (
                    controlled_motion_module.canonical_solver_input_digest(solver_input)),
                'jointNames': solver_input['jointNames'],
                'sourceClock': [[f['sourceFrameIndex'], f['sourceTimeSec']]
                                for f in solver_input['frames']],
                'registeredSourceJoints': [[[.1, 1., 0.]]] * 2,
                'registration': {'cyclic': True},
                'sourceAdmissionEstablished': False,
            })
        candidate = copy.deepcopy(solver_input)
        candidate['frames'][0]['joints']['pelvis'][0] = 0.20
        candidate['fixedRig'] = {'version': 1, 'coordinates': [[0.20, 1.0, 0.0]]}
        previous_report = {'applied': False, 'reason': 'earlier_candidate'}
        controlled_motion_module.retain_rejected_fit_candidate(
            candidate, previous_report, solver_input)
        prior_references.append(previous_report['rejectedFitDiagnostic'])
        other_report = {'applied': False, 'reason': 'same_candidate_other_stage'}
        controlled_motion_module.retain_rejected_fit_candidate(
            candidate, other_report, solver_input)
        prior_references.append(other_report['rejectedFitDiagnostic'])
        candidate = copy.deepcopy(candidate)
        candidate["frames"][0]["joints"]["pelvis"][0] = 0.25
        candidate["fixedRig"] = {"version": 1, "coordinates": [[0.25, 1.0, 0.0]]}
        report = {"applied": False, "reason": "sourceFootContactArticulation"}
        controlled_motion_module.retain_rejected_fit_candidate(candidate, report, solver_input)
        if child_interval:
            # Aggregate returned the parent, not the failed child's geometry.
            report = {'applied': False, 'reason': 'retained_interval_not_admitted',
                      'rejectedFitDiagnostic': report['rejectedFitDiagnostic']}
        return payload, report

    monkeypatch.setattr(controlled_motion_module, "fit_controlled_motion", fake_fit)
    payload = {
        "fps": 30.0,
        "frameCount": 2,
        "jointNames": ["pelvis"],
        "frames": [
            {
                "timeSec": time_sec,
                "sourceFrameIndex": index,
                "sourceTimeSec": time_sec,
                "sourceJoints": {"pelvis": [0.0, 1.0, 0.0]},
                "joints": {"pelvis": [0.0, 1.0, 0.0]},
            }
            for index, time_sec in enumerate((0.0, 1.0 / 30.0))
        ],
    }
    original_joints = copy.deepcopy([frame["joints"] for frame in payload["frames"]])

    result, _ = bake_and_rank_module.constrain_baked_payload_to_source_articulation(
        payload,
        timeout_seconds=12.5,
        fit_input_capture_directory=tmp_path,
        fit_input_variant_identity="rejected-high-pull-fit",
    )

    fit_report = result["controlledMotionFit"]
    diagnostic_reference = fit_report["rejectedFitDiagnostic"]
    diagnostic_path = Path(diagnostic_reference["path"])
    previous_path = Path(prior_references[0]['path'])
    assert previous_path != diagnostic_path
    assert Path(prior_references[1]['path']) not in {previous_path, diagnostic_path}
    assert prior_references[0]['sha256'] == hashlib.sha256(previous_path.read_bytes()).hexdigest()
    assert prior_references[1]['sha256'] == hashlib.sha256(
        Path(prior_references[1]['path']).read_bytes()).hexdigest()
    previous = json.loads(previous_path.read_text(encoding='utf-8'))
    assert previous['candidatePayload']['frames'][0]['joints']['pelvis'][0] == 0.20
    assert previous['fitReport']['reason'] == 'earlier_candidate'
    diagnostic = json.loads(diagnostic_path.read_text(encoding="utf-8"))
    receipt = json.loads(Path(fit_report["fitInputReceipt"]["path"]).read_text(encoding="utf-8"))
    assert [frame["joints"] for frame in result["frames"]] == original_joints
    assert diagnostic["candidatePayload"]["frames"][0]["joints"]["pelvis"][0] == 0.25
    assert diagnostic["candidatePayload"]["fixedRig"]["coordinates"][0][0] == 0.25
    assert diagnostic["inputReceipt"] == fit_report["fitInputReceipt"]
    assert diagnostic["inputReceipt"]["sha256"] == hashlib.sha256(
        Path(diagnostic["inputReceipt"]["path"]).read_bytes()
    ).hexdigest()
    assert diagnostic["candidatePoseDigest"] == pose_digest(diagnostic["candidatePayload"])
    assert diagnostic_reference["candidatePoseDigest"] == diagnostic["candidatePoseDigest"]
    assert diagnostic_reference["sha256"] == hashlib.sha256(diagnostic_path.read_bytes()).hexdigest()
    assert receipt["fitKwargs"] == {"timeout_seconds": 12.5}
    if child_interval:
        assert diagnostic["solverInputPayloadDigest"] != receipt["solverInputPayloadDigest"]
        binding = diagnostic['sourceRegistrationDiagnostic']
        path = Path(binding['path'])
        assert binding['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert binding['sourceAdmissionEstablished'] is False
        registration = json.loads(path.read_bytes())
        assert controlled_motion_module.source_registration_matches_input(
            registration, diagnostic['solverInputPayload'])
        assert 'sourceRegistrationDiagnostic' not in fit_report
    else:
        assert diagnostic["solverInputPayloadDigest"] == receipt["solverInputPayloadDigest"]
