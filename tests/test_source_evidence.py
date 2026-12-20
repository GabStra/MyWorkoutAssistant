import hashlib
import json
import subprocess
from types import SimpleNamespace
from pathlib import Path

import pytest

from exercise_motion_pkg import bake_and_rank as bake
from exercise_motion_pkg.source_evidence import (
    MAX_OBSERVED_OBJECT_COUNT, POLICY_VERSION, aggregate_evidence, evidence_inventory,
    evidence_response_token_budget, evidence_schema, evidence_prompt, correct_incomplete_evidence,
    permits_cyclic_phase_order, return_cycle_evidence_choices, source_requirements,
    cycle_semantic_question, resolve_cycle_semantics,
    resolve_semantic_evidence, bounded_interpolate_exposure_track,
)


def test_bounded_interpolation_is_explicit_inferred_and_keeps_exposure_clock():
    result = bounded_interpolate_exposure_track(
        exposure_ordinals=[10, 11, 12, 13],
        observed_values=[0.0, None, 2.0, 3.0],
        observed_confidences=[.9, None, .8, .9],
    )
    assert result["resolved"] is True
    assert result["values"] == [0.0, 1.0, 2.0, 3.0]
    assert result["sampleProvenance"] == [
        "observed", "inferred_linear_interpolation", "observed", "observed",
    ]
    assert result["uncertainty"]["status"] == "inferred_not_observed"
    assert result["uncertainty"]["exposureClockPreserved"] is True


@pytest.mark.parametrize("kwargs,reason", [
    ({"exposure_ordinals": [0, 1, 3], "observed_values": [0., None, 2.],
      "observed_confidences": [.9, None, .9]}, "invalid_exposure_grid"),
    ({"exposure_ordinals": [0, 1, 2, 3], "observed_values": [0., None, None, 3.],
      "observed_confidences": [.9, None, None, .9]}, "unbounded_or_unsupported_gap"),
    ({"exposure_ordinals": [0, 1, 2], "observed_values": [0., None, 2.],
      "observed_confidences": [.2, None, .9]}, "low_confidence_observed_sample"),
    ({"exposure_ordinals": [0, 1, 2], "observed_values": [0., 1., 2.],
      "observed_confidences": [.9, .1, .9]}, "low_confidence_observed_sample"),
])
def test_bounded_interpolation_fails_closed(kwargs, reason):
    result = bounded_interpolate_exposure_track(**kwargs)
    assert result == {"resolved": False, "reason": reason}


def contract():
    return {'definingAction': 'Extend hips and knees, then bend and raise elbows outward without a front-rack catch.',
            'completionMode': 'distinct_end_state', 'actionDefinitionAuthority': 'structured_definition',
            'actionDefinitionStatus': 'defined', 'variantQualifiers': [],
            'motionContext': {'primaryEquipment': {'name': 'Barbell', 'type': 'BARBELL'}}}


def frames():
    return [{'id': f'{group}:{index}', 'sampling': group, 'timestampSeconds': index - 1}
            for group in ('uniform', 'motion') for index in (1, 2, 3)]


def supported(requirements, inventory):
    uniform = [f['id'] for f in inventory if f['sampling'] == 'uniform']
    motion = [f['id'] for f in inventory if f['sampling'] == 'motion']
    observations = []
    for requirement in requirements:
        rid = requirement['id']
        if rid == 'clean_interval':
            ids = uniform
        elif rid in {'action', 'completion'}:
            ids = motion[:requirement.get('minimumDistinctFrameCount', 2)]
        elif rid.startswith('phase_'):
            index = int(rid.split('_', 1)[1]) - 1
            ids = motion[index:index + 1]
        else:
            ids = motion[:1]
        observations.append({'requirementId': rid, 'verdict': 'supported',
                             'evidenceFrameIds': ids,
                             **({'observedObjectCount': requirement['minimumObjectCount']}
                                if 'minimumObjectCount' in requirement else {})})
    return {'observations': observations}


def semantic_reply(payload, requirements):
    labels = {row['id']: row['description'] for row in requirements}
    observations = {}
    for row in payload['observations']:
        label = labels[row['requirementId']]
        observations.setdefault(label, {**{key: value for key, value in row.items() if key != 'requirementId'},
                                        'requirement': label})
    return {'observations': list(observations.values())}


@pytest.mark.parametrize('fault', [None, 'mixed_ids', 'contradicted', 'wrong_requirement'])
def test_uniform_coverage_choice_is_expanded_by_code_only_for_explicit_supported_claim(fault):
    requirements, inventory = source_requirements(contract(), []), frames()
    payload = semantic_reply(supported(requirements, inventory), requirements)
    row = payload['observations'][-1] if fault != 'wrong_requirement' else payload['observations'][0]
    row['evidenceFrameIds'] = ['all_uniform_samples']
    if fault == 'mixed_ids': row['evidenceFrameIds'].append('uniform:1')
    if fault == 'contradicted': row['verdict'] = 'contradicted'
    normalized = resolve_semantic_evidence(payload, requirements, inventory)
    result = aggregate_evidence(normalized, requirements, inventory)
    assert result['passed'] is (fault is None)
    if fault is None:
        assert result['observations'][-1]['evidenceFrameIds'] == ['uniform:1', 'uniform:2', 'uniform:3']


@pytest.mark.parametrize('complete', [True, False])
def test_uniform_coverage_gets_one_targeted_correction(complete):
    requirements, inventory = source_requirements(contract(), []), frames()
    payload = supported(requirements, inventory)
    payload['observations'][-1]['evidenceFrameIds'] = ['uniform:1']
    calls = []

    def request(targeted, frames, prompt, schema):
        calls.append([row['id'] for row in targeted])
        reply = supported(targeted, frames)
        if not complete:
            reply['observations'][0]['evidenceFrameIds'] = ['uniform:1']
        return semantic_reply(reply, targeted)

    merged, receipt = correct_incomplete_evidence(payload, requirements, inventory, request)
    assert calls == [['clean_interval']]
    assert receipt['attempted'] is True
    assert aggregate_evidence(merged, requirements, inventory)['passed'] is complete
    assert merged['observations'][:-1] == payload['observations'][:-1]


@pytest.mark.parametrize('ids', [['uniform:1', 'uniform:3', 'uniform:1'], ['uniform:missing']])
def test_invalid_frame_references_get_targeted_correction_without_losing_valid_rows(ids):
    requirements, inventory = source_requirements(contract(), []), frames()
    payload = supported(requirements, inventory)
    completion = next(row for row in payload['observations'] if row['requirementId'] == 'completion')
    completion['evidenceFrameIds'] = ids
    retained = [row for row in payload['observations'] if row['requirementId'] != 'completion']
    calls = []

    def request(targeted, frames, prompt, schema):
        calls.append([row['id'] for row in targeted])
        return semantic_reply(supported(targeted, frames), targeted)

    merged, receipt = correct_incomplete_evidence(payload, requirements, inventory, request)
    assert calls == [['completion']]
    assert receipt['attempted'] is True
    assert aggregate_evidence(merged, requirements, inventory)['passed']
    assert [row for row in merged['observations'] if row['requirementId'] != 'completion'] == retained


@pytest.mark.parametrize('mode', ['stable_hold', 'active_travel'])
def test_continuous_action_does_not_promote_proposed_entry_exit_phases(mode):
    target = contract()
    target.update(completionMode=mode, requiredPhases=['Enter position', 'Finish countdown'],
                  requiredPhasesAuthority='contract_proposal',
                  motionContext={'exerciseDefinition': {'definingAction': 'Sustain the prescribed action'}})
    assert not any(row['id'].startswith('phase_') for row in source_requirements(target, []))
    target['motionContext']['exerciseDefinition']['requiredPhases'] = ['Explicit first action', 'Explicit second action']
    assert [row['description'] for row in source_requirements(target, [])
            if row['id'].startswith('phase_')] == ['Explicit first action', 'Explicit second action']
    target['requiredPhasesAuthority'] = 'trusted'
    assert [row['description'] for row in source_requirements(target, [])
            if row['id'].startswith('phase_')] == target['requiredPhases']


@pytest.mark.parametrize('fault', ['unknown_requirement', 'duplicate', 'missing', 'bad_frame',
                                 'string_boolean', 'empty', 'single_pose', 'coverage', 'prose'])
def test_structured_source_invalid_evidence_stays_unresolved(fault):
    requirements = source_requirements(contract(), [])
    inventory = frames()
    payload = supported(requirements, inventory)
    row = payload['observations'][0]
    if fault == 'unknown_requirement': row['requirementId'] = 'must_start_on_floor'
    elif fault == 'duplicate': payload['observations'].append(dict(row))
    elif fault == 'missing': payload['observations'].pop()
    elif fault == 'bad_frame': row['evidenceFrameIds'] = ['motion:39']
    elif fault == 'string_boolean': row['verdict'] = 'true'
    elif fault == 'empty': row['evidenceFrameIds'] = []
    elif fault == 'single_pose': row['evidenceFrameIds'] = ['uniform:1', 'motion:1']
    elif fault == 'coverage': payload['observations'][-1]['evidenceFrameIds'] = ['uniform:1']
    elif fault == 'prose': payload['observedExercise'] = 'deadlift'
    result = aggregate_evidence(payload, requirements, inventory)
    assert result['passed'] is False
    assert result['reviewStatus'] == 'incomplete'


def test_structured_source_grounded_contradiction_is_rejected_and_uncertainty_is_not():
    requirements, inventory = source_requirements(contract(), []), frames()
    payload = supported(requirements, inventory)
    assert aggregate_evidence(payload, requirements, inventory)['passed'] is True
    payload['observations'][0].update(verdict='contradicted', evidenceFrameIds=['motion:2'])
    assert aggregate_evidence(payload, requirements, inventory)['reviewStatus'] == 'rejected'
    payload['observations'][0].update(verdict='unresolved', evidenceFrameIds=[])
    assert aggregate_evidence(payload, requirements, inventory)['reviewStatus'] == 'incomplete'


def test_structured_source_approved_phases_are_checked_in_order():
    target = {**contract(), 'requiredPhases': ['extend legs', 'bend elbows']}
    requirements, inventory = source_requirements(target, []), frames()
    payload = supported(requirements, inventory)
    phases = [r for r in payload['observations'] if r['requirementId'].startswith('phase_')]
    phases[0]['evidenceFrameIds'], phases[1]['evidenceFrameIds'] = ['motion:2'], ['motion:1']
    assert 'phase_order_not_established' in aggregate_evidence(payload, requirements, inventory)['errors']
    phases[1]['evidenceFrameIds'] = ['motion:3']
    assert aggregate_evidence(payload, requirements, inventory)['passed'] is True


def test_shared_turning_frame_is_valid_but_identical_singletons_are_not():
    requirements = source_requirements({**contract(), 'requiredPhases': ['raise', 'reverse']}, [])
    inventory = frames()
    payload = supported(requirements, inventory)
    phases = [row for row in payload['observations'] if row['requirementId'].startswith('phase_')]
    phases[0]['evidenceFrameIds'] = ['motion:1', 'motion:2']
    phases[1]['evidenceFrameIds'] = ['motion:2', 'motion:3']
    assert aggregate_evidence(payload, requirements, inventory)['passed']
    for row in phases:
        row['evidenceFrameIds'] = ['motion:2']
    for cyclic in (False, True):
        result = aggregate_evidence(payload, requirements, inventory, allow_cyclic_phase_order=cyclic)
        assert not result['passed']
        assert 'phase_order_not_established' in result['errors']


def test_return_to_start_accepts_one_cycle_rotation_but_not_reordering_or_anchored_rotation():
    target = {**contract(), 'movementType': 'repetition', 'completionMode': 'return_to_start',
              'requiredPhases': ['lower', 'rise']}
    requirements = source_requirements(target, [])
    inventory = frames()
    payload = supported(requirements, inventory)
    phases = [row for row in payload['observations'] if row['requirementId'].startswith('phase_')]
    phases[0]['evidenceFrameIds'] = ['motion:3']
    phases[1]['evidenceFrameIds'] = ['motion:1']
    assert aggregate_evidence(payload, requirements, inventory)['reviewStatus'] == 'incomplete'
    assert aggregate_evidence(payload, requirements, inventory,
        allow_cyclic_phase_order=True)['passed'] is True

    # A three-phase non-rotation must remain unresolved even though each
    # individual phase has a distinct timestamp.
    target3 = {**target, 'requiredPhases': ['lower', 'pause', 'rise']}
    requirements3 = source_requirements(target3, [])
    payload3 = supported(requirements3, inventory)
    by_id = {row['requirementId']: row for row in payload3['observations']}
    by_id['phase_1']['evidenceFrameIds'] = ['motion:1']
    by_id['phase_2']['evidenceFrameIds'] = ['motion:3']
    by_id['phase_3']['evidenceFrameIds'] = ['motion:2']
    assert 'phase_order_not_established' in aggregate_evidence(payload3, requirements3, inventory,
        allow_cyclic_phase_order=True)['errors']

    assert permits_cyclic_phase_order(target) is True
    assert permits_cyclic_phase_order({**target, 'movementType': 'cyclic'}) is True
    assert permits_cyclic_phase_order({**target, 'startPoseConstraints': {'posture': 'standing'}}) is True
    assert permits_cyclic_phase_order({**target, 'source': 'user', 'validStartState': 'standing'}) is False
    assert permits_cyclic_phase_order({**target, 'movementType': 'cyclic',
                                      'source': 'user', 'validStartState': 'standing'}) is False


def test_retained_squat_incomplete_evidence_gets_one_targeted_correction_and_preserves_others():
    target = {**contract(), 'movementType': 'repetition', 'completionMode': 'return_to_start',
              'definingAction': 'Lower by bending the hips and knees, then rise to standing.',
              'requiredPhases': ['lower by bending the hips and knees', 'rise to standing']}
    requirements = source_requirements(target, [
        {'normalizedName': 'barbell', 'role': 'active_implement', 'minimumObjectCount': 1},
    ])
    inventory = [
        {'id': f'{group}:{index}', 'sampling': group,
         'timestampSeconds': (index - 1) * 0.125}
        for group, count in (('uniform', 16), ('motion', 28))
        for index in range(1, count + 1)
    ]
    initial = supported(requirements, inventory)
    by_id = {row['requirementId']: row for row in initial['observations']}
    by_id['completion']['evidenceFrameIds'] = ['uniform:1', 'uniform:16']
    by_id['phase_1']['evidenceFrameIds'] = ['uniform:1', 'uniform:16']
    by_id['phase_2']['evidenceFrameIds'] = ['uniform:1', 'uniform:16']
    first = aggregate_evidence(initial, requirements, inventory, allow_cyclic_phase_order=True)
    assert first['reviewStatus'] == 'incomplete'
    assert first['errors'] == ['sequence_evidence_missing', 'phase_order_not_established']
    assert first['correctionRequirementIds'] == ['completion', 'phase_1', 'phase_2']

    correction = {'observations': [
        {'requirementId': 'completion', 'verdict': 'supported',
         'evidenceFrameIds': ['uniform:1', 'motion:8', 'uniform:16']},
        # This cut begins at the bottom: rise is seen before the descent phase.
        {'requirementId': 'phase_1', 'verdict': 'supported',
         'evidenceFrameIds': ['motion:18', 'motion:28']},
        {'requirementId': 'phase_2', 'verdict': 'supported',
         'evidenceFrameIds': ['motion:6', 'motion:8']},
    ]}
    calls = []
    def request(targeted, choices, prompt, schema):
        calls.append((targeted, choices, prompt, schema))
        return semantic_reply(correction, targeted)
    merged, receipt = correct_incomplete_evidence(initial, requirements, inventory, request,
        allow_cyclic_phase_order=True)
    assert len(calls) == 1
    assert [item['id'] for item in calls[0][0]] == ['completion', 'phase_1', 'phase_2']
    assert calls[0][2].find('one cyclic rotation') >= 0
    rows = {row['requirementId']: row for row in merged['observations']}
    assert rows['action'] == by_id['action']
    assert rows['equipment_1'] == by_id['equipment_1']
    assert rows['clean_interval'] == by_id['clean_interval']
    assert receipt['attempted'] is True
    assert receipt['after']['passed'] is True
    # The production cache's retained-approval path reparses rawResponse. A
    # canonical merged response must round-trip through that same extractor.
    retained_raw = json.dumps(merged, separators=(',', ':'))
    reparsed = bake.extract_json_object(retained_raw)
    assert aggregate_evidence(reparsed, requirements, inventory,
        allow_cyclic_phase_order=True)['passed'] is True


@pytest.mark.parametrize('fault', [None, 'missing_runs', 'overlap', 'invalid_index'])
def test_multicycle_choices_bind_a_complete_cycle_to_sparse_source_time(fault):
    metrics = {'required': True, 'passed': True, 'hasCompleteMajorCycle': True,
               'hasSingleMajorCycle': False, 'phaseSignalEvidence': {'resolved': True},
               'sampleCount': 8, 'sampleFrameIndices': list(range(0, 15, 2)),
               'majorPhaseSequence': ['low', 'high', 'low', 'high'],
               'majorPhaseRuns': [
                   {'phase': 'low', 'startFrameIndex': 0, 'endFrameIndex': 1, 'extremumFrameIndex': 0},
                   {'phase': 'high', 'startFrameIndex': 2, 'endFrameIndex': 2, 'extremumFrameIndex': 2},
                   {'phase': 'low', 'startFrameIndex': 3, 'endFrameIndex': 4, 'extremumFrameIndex': 4},
                   {'phase': 'high', 'startFrameIndex': 5, 'endFrameIndex': 7, 'extremumFrameIndex': 6},
               ]}
    pose = {'frames': [{'sourceTimeSec': index / 4} for index in range(15)]}
    frames = [{'id': f'f:{index}', 'timestampSeconds': index / 2} for index in range(8)]
    if fault == 'missing_runs':
        metrics.pop('majorPhaseRuns')
    elif fault == 'overlap':
        metrics['majorPhaseRuns'][1]['startFrameIndex'] = 1
    elif fault == 'invalid_index':
        metrics['majorPhaseRuns'][-1]['endFrameIndex'] = 99
    choices = return_cycle_evidence_choices(metrics, pose, frames)
    if fault is not None:
        assert choices is None
        return
    assert choices['sequence'] == ['low', 'high', 'low']
    assert choices['roleTimes'] == {'start': 0.0, 'excursion': 1.0, 'return': 2.0}
    assert choices['roleFrameIds'] == {'start': 'f:0', 'excursion': 'f:2', 'return': 'f:4'}


def test_native_track_clock_preserves_many_to_one_pose_observations_and_rejects_bad_clocks():
    pose = {'frames': [{'sourceTimeSec': index / 4} for index in range(5)]}
    metrics = {'required': True, 'passed': True, 'hasCompleteMajorCycle': True,
               'hasSingleMajorCycle': True, 'phaseSignalEvidence': {'resolved': True},
               'sampleCount': 5, 'sampleFrameIndices': [0, 0, 1, 1, 2],
               'majorPhaseSequence': ['low', 'high', 'low'], 'maxFrameIndex': 2,
               'edgeMarginFrameCount': 1}
    frames = [{'id': 'uniform:1', 'sampling': 'uniform', 'timestampSeconds': 0.0}]
    native_times = [0.0, 0.2, 0.4, 0.6, 0.8]
    choices = return_cycle_evidence_choices(
        metrics, pose, frames, native_observation_times=native_times)
    assert choices is not None
    assert choices['roleTimes'] == {'start': 0.0, 'excursion': 0.4, 'return': 0.8}
    assert choices['additionalFrames'] == [
        {'id': 'cycle:excursion', 'sampling': 'cycle', 'timestampSeconds': 0.4},
        {'id': 'cycle:return', 'sampling': 'cycle', 'timestampSeconds': 0.8},
    ]
    for bad_clock in (None, [0.0, 0.2], [0.0, 0.2, float('nan'), 0.6, 0.8],
                      [0.0, 0.2, 0.4, 0.4, 0.8]):
        assert return_cycle_evidence_choices(
            metrics, pose, frames, native_observation_times=bad_clock) is None
    assert return_cycle_evidence_choices(metrics, pose, frames) is None


def test_code_owned_cycle_choices_prevent_three_bottom_frames_from_proving_completion():
    target = {**contract(), 'completionMode': 'return_to_start',
              'requiredPhases': ['lower', 'rise']}
    requirements = source_requirements(target, [])
    inventory = [
        {'id': 'uniform:1', 'sampling': 'uniform', 'timestampSeconds': 0.0},
        {'id': 'motion:9', 'sampling': 'motion', 'timestampSeconds': 1.0},
        {'id': 'uniform:16', 'sampling': 'uniform', 'timestampSeconds': 2.0},
        {'id': 'motion:12', 'sampling': 'motion', 'timestampSeconds': 1.5},
    ]
    pose = {'sourcePoseSampleBoundaryToleranceSeconds': 0.25, 'frames': [
        {'sourceTimeSec': 0.0}, {'sourceTimeSec': 0.5}, {'sourceTimeSec': 1.0},
        {'sourceTimeSec': 1.5}, {'sourceTimeSec': 2.0},
    ]}
    metrics = {'required': True, 'passed': True, 'hasCompleteMajorCycle': True,
        'hasSingleMajorCycle': True, 'phaseSignalEvidence': {'resolved': True},
        'majorPhaseSequence': ['low', 'high', 'low'], 'sampleCount': 5,
        'maxFrameIndex': 2, 'minFrameIndex': 4, 'edgeMarginFrameCount': 1}
    choices = return_cycle_evidence_choices(metrics, pose, inventory)
    assert choices['roleFrameIds'] == {
        'start': 'uniform:1', 'excursion': 'motion:9', 'return': 'uniform:16'}

    payload = supported(requirements, inventory)
    rows = {row['requirementId']: row for row in payload['observations']}
    rows['completion']['evidenceFrameIds'] = ['uniform:1', 'motion:12', 'uniform:16']
    rows['phase_1']['evidenceFrameIds'] = ['uniform:1', 'uniform:16']
    rows['phase_2']['evidenceFrameIds'] = ['uniform:1', 'uniform:16']
    result = aggregate_evidence(payload, requirements, inventory,
        allow_cyclic_phase_order=True, cycle_choices=choices)
    assert result['reviewStatus'] == 'incomplete'
    assert 'cycle_role_evidence_missing' in result['errors']

    # The correction lets the model assign semantics, not invent numeric refs.
    merged, receipt = correct_incomplete_evidence(payload, requirements, inventory,
        lambda targeted, allowed, prompt, schema: {
            'earlier_interval_action': 'rise',
            'later_interval_action': 'lower',
        }, allow_cyclic_phase_order=True, cycle_choices=choices)
    assert receipt['after']['passed'] is True
    merged_rows = {row['requirementId']: row for row in merged['observations']}
    assert merged_rows['completion']['evidenceFrameIds'] == [
        'uniform:1', 'motion:9', 'uniform:16']
    assert merged_rows['phase_1']['evidenceFrameIds'] == ['motion:9', 'uniform:16']
    assert merged_rows['phase_2']['evidenceFrameIds'] == ['uniform:1', 'motion:9']

    # An omitted pose detection must not shift the measured excursion timestamp.
    sparse_metrics = {**metrics, 'sampleCount': 4, 'sampleFrameIndices': [0, 2, 3, 4],
                      'maxFrameIndex': 1, 'minFrameIndex': 3}
    mapped = return_cycle_evidence_choices(sparse_metrics, pose, inventory)
    assert mapped['roleFrameIds'] == choices['roleFrameIds']
    assert return_cycle_evidence_choices(
        {**sparse_metrics, 'sampleFrameIndices': [0, 2, 2, 4]}, pose, inventory
    ) is None

    sparse = return_cycle_evidence_choices(metrics, pose, [
        {'id': 'uniform:1', 'sampling': 'uniform', 'timestampSeconds': 0.0},
        {'id': 'motion:1', 'sampling': 'motion', 'timestampSeconds': 0.25},
        {'id': 'uniform:16', 'sampling': 'uniform', 'timestampSeconds': 2.0},
    ])
    assert sparse['roleFrameIds']['excursion'] == 'cycle:excursion'
    assert sparse['additionalFrames'] == [
        {'id': 'cycle:excursion', 'sampling': 'cycle', 'timestampSeconds': 1.0}]


def test_structurally_invalid_initial_evidence_is_not_salvaged_by_targeted_correction():
    requirements = source_requirements({**contract(), 'movementType': 'repetition',
        'completionMode': 'return_to_start'}, [])
    inventory = frames()
    payload = supported(requirements, inventory)
    payload['unexpected'] = 'must remain invalid'
    calls = []
    merged, receipt = correct_incomplete_evidence(payload, requirements, inventory,
        lambda *args: calls.append(args) or {'observations': []})
    assert calls == []
    assert merged == payload
    assert receipt['attempted'] is False
    assert receipt['before']['reviewStatus'] == 'incomplete'


@pytest.mark.parametrize('fault', [None, 'duplicate_action', 'unknown_action', 'unresolved',
                                  'missing_action', 'extra_field', 'wrong_equipment_count', 'missing_count'])
def test_measured_cycle_semantics_owns_references_and_completion(fault):
    target = {**contract(), 'movementType': 'repetition', 'completionMode': 'return_to_start',
              'requiredPhases': ['lower', 'rise']}
    requirements = source_requirements(target, [{'normalizedName': 'barbell', 'minimumObjectCount': 1}])
    inventory = frames()
    choices = {'roleFrameIds': {'start': 'uniform:1', 'excursion': 'uniform:2', 'return': 'uniform:3'},
               'spanChoices': [{'frameIds': ['uniform:1', 'uniform:2']},
                               {'frameIds': ['uniform:2', 'uniform:3']}]}
    semantic = [row for row in requirements if row['id'] != 'completion'
                and not row['id'].startswith('phase_')]
    payload = supported(semantic, [row for row in inventory if row['sampling'] == 'uniform'])
    # This fixture helper normally cites motion samples; the semantic request
    # only supplies the uniform sheet plus separately attached role images.
    for row in payload['observations']:
        if row['requirementId'] != 'clean_interval':
            row['evidenceFrameIds'] = ['uniform:1', 'uniform:2'] if row['requirementId'] == 'action' else ['uniform:1']
    payload.update(earlier_interval_action='rise', later_interval_action='lower')
    prompt, schema = cycle_semantic_question(requirements, inventory, first_role_image=2)
    assert 'phase_1' not in prompt and 'cycle_span_1' not in prompt
    assert json.dumps(schema) in prompt
    assert 'completionVerdict' not in schema['properties']
    assert schema['properties']['earlier_interval_action']['enum'] == ['lower', 'rise', 'unresolved']
    if fault == 'duplicate_action':
        payload['later_interval_action'] = 'rise'
    elif fault == 'unknown_action':
        payload['earlier_interval_action'] = 'invented action'
    elif fault == 'unresolved':
        payload['earlier_interval_action'] = 'unresolved'
    elif fault == 'missing_action':
        del payload['later_interval_action']
    elif fault == 'extra_field':
        payload['completionVerdict'] = 'supported'
    elif fault == 'missing_count':
        next(row for row in payload['observations'] if row['requirementId'] == 'equipment_1').pop('observedObjectCount')
    elif fault == 'wrong_equipment_count':
        next(row for row in payload['observations'] if row['requirementId'] == 'equipment_1')['observedObjectCount'] = 0
    normalized = resolve_cycle_semantics(payload, requirements, inventory, choices)
    result = aggregate_evidence(normalized, requirements, inventory,
                                allow_cyclic_phase_order=True, cycle_choices=choices)
    assert result['passed'] is (fault is None)
    if fault in ('missing_count', 'wrong_equipment_count'):
        assert result['errors'] == ['equipment_quantity_unverified']
        assert result['unresolvedRequirementIds'] == ['equipment_1']
    if fault is None:
        rows = {row['requirementId']: row for row in normalized['observations']}
        assert rows['phase_2']['evidenceFrameIds'] == ['uniform:1', 'uniform:2']
        assert rows['phase_1']['evidenceFrameIds'] == ['uniform:2', 'uniform:3']
        assert rows['completion']['evidenceFrameIds'] == ['uniform:1', 'uniform:2', 'uniform:3']


def test_source_review_video_binding_rejects_changed_video_or_frame(tmp_path, monkeypatch):
    video=tmp_path/'source.mp4';video.write_bytes(b'original video')
    frame=tmp_path/'frame.png';frame.write_bytes(b'actual source frame')
    def frames(*args,**kwargs):return [{'sha256':hashlib.sha256(frame.read_bytes()).hexdigest()}]
    monkeypatch.setattr(bake,'source_cut_review_frame_evidence',frames)
    before=frames();digest=bake.file_sha256(video)
    def bind():return bake.source_cut_review_video_evidence(reviewed_video_path=video,original_source_path=video,
        reviewed_video_sha256=digest,original_source_sha256=digest,review_frame_inputs_before=before,
        candidates=[],frame_count=1)
    evidence,changed=bind();assert not changed
    assert evidence['sourceCutReviewVideoSha256After']==digest
    video.write_bytes(b'changed video');assert bind()[1]
    video.write_bytes(b'original video');frame.write_bytes(b'changed frame');assert bind()[1]


def test_measured_cycle_preserves_reviewed_endpoint_and_code_owned_witnesses(tmp_path, monkeypatch):
    action = ('Hang wearing a weighted vest, pull upward until the chin clears the bar, '
              'then lower under control to the starting hang.')
    requirements = source_requirements({**contract(), 'definingAction': action,
        'completionMode': 'return_to_start', 'requiredPhases': ['pull upward', 'lower']}, [])
    prompt, schema = cycle_semantic_question(requirements, frames(), first_role_image=1,
                                             review_defining_action=True)
    assert action in prompt
    assert 'reviewed_action_visibility' in schema['required']
    choices = {'roleFrameIds': {'start': 'uniform:1', 'excursion': 'uniform:2', 'return': 'uniform:3'},
               'spanChoices': [{'frameIds': ['uniform:1', 'uniform:2']},
                               {'frameIds': ['uniform:2', 'uniform:3']}]}
    measured = [row for row in requirements if row['id'] in {'action', 'completion'}
                or row['id'].startswith('phase_')]
    payload = {'earlier_interval_action': 'pull upward', 'later_interval_action': 'lower',
               'reviewed_action_visibility': 'unresolved'}
    resolved = resolve_cycle_semantics(payload, measured, frames(), choices)
    row = next(row for row in resolved['observations'] if row['requirementId'] == 'action')
    assert row == {'requirementId': 'action', 'verdict': 'unresolved',
                   'evidenceFrameIds': ['uniform:1', 'uniform:2', 'uniform:3']}
    old = {'sourceCycleEvidenceChoices': choices, 'gates': {'structuredEvidence': {}}}
    assert not bake.source_measured_action_review_is_current(old)
    old['gates']['structuredEvidence']['correction'] = {'reviewedActionVisibility': 'supported'}
    assert bake.source_measured_action_review_is_current(old)
    from PIL import Image
    images = []
    for role, color in zip(('start', 'excursion', 'return'), ('red', 'green', 'blue')):
        path = tmp_path / f'{role}.png'
        Image.new('RGB', (100, 100), color).save(path)
        images.append(path)
    choices['roleTimes'] = {'start': 0., 'excursion': 1., 'return': 2.}
    pose = {'coordinateSpace': 'normalized_image_xy',
            'sourcePoseSampleBoundaryToleranceSeconds': .01,
            'frames': [{'sourceTimeSec': float(index), 'joints': {'nose': [.5, .4],
                'left_wrist': [.3, .2], 'right_wrist': [.7, .2], 'left_shoulder': [.4, .6]}}
                for index in range(3)]}
    details = bake.source_cycle_head_anchor_details(images, choices, pose, tmp_path / 'details')
    assert [path.stem for path in details] == ['start', 'excursion', 'return']
    for original, detail in zip(images, details):
        with Image.open(original) as full, Image.open(detail) as crop:
            assert crop.getpixel((0, 0)) == full.getpixel((0, 0))
            assert crop.width < full.width and crop.height < full.height
    choices['roleTimes']['excursion'] = 1.1
    assert bake.source_cycle_head_anchor_details(images, choices, pose, tmp_path / 'wrong') == []
    target = {**contract(), 'definingAction': action, 'requiredPhases': ['pull upward', 'lower'],
        'observableMotionSpec': {'motionPattern': 'body_toward_anchor', 'referenceRegions': ['head']}}
    original_prompt = 'Structured movement contract: ' + json.dumps(target)
    assert bake.source_cut_review_contract(original_prompt)['definingAction'] == action
    candidate = bake.SourceCutCandidate(candidate_id='candidate', frame_paths=[],
        window=bake.DetectionWindow(index=0, start_seconds=0., end_seconds=2.),
        exercise_motion_contract=target)
    original_prompt = bake.build_source_cut_candidate_choice_prompt(exercise_name='Pull-Up',
        candidate_title='Actual source',candidate=candidate,exercise_motion_contract=target)
    assert 'Structured movement contract: ' not in original_prompt
    assert bake.source_cut_review_contract(original_prompt,candidate=candidate)['definingAction'] == action
    ranking = bake.LoopRanking(score=1., reasons=[], payload={'selectedCandidateId': 'candidate',
        'selectedScorecard': {'passed': True}})
    monkeypatch.setattr(bake, 'source_cut_ranking_has_vlm_approval', lambda value: True)
    checked, raw = bake.review_source_cut_measured_action(candidate=candidate, ranking=ranking,
        original_prompt=original_prompt, caption_images=lambda **kwargs: pytest.fail('missing context must not ask'),
        request_kwargs={})
    assert checked is ranking  # Missing supplementary crops do not override the scorecard.
    assert raw == []
    paths = [*images, *details]
    context = {'hasHeadAnchorDetails': True, 'choices': choices, 'frameInventory': frames(),
               'imagePaths': [str(path) for path in paths],
               'imageSha256': [bake.file_sha256(path) for path in paths],
               'sourceVideoSha256': 'exact-source'}
    candidate = bake.SourceCutCandidate(candidate_id='candidate', frame_paths=[],
        window=candidate.window, motion_coverage={'measuredActionReviewContext': context},
        question_cache_dir=tmp_path / 'questions',exercise_motion_contract=target)
    def caption(**kwargs):
        assert action in kwargs['prompt'] and kwargs['frame_paths'] == paths
        return json.dumps({'earlier_interval_action': 'pull upward', 'later_interval_action': 'lower',
                           'reviewed_action_visibility': 'contradicted'})
    checked, raw = bake.review_source_cut_measured_action(candidate=candidate, ranking=ranking,
        original_prompt=original_prompt, caption_images=caption, request_kwargs={})
    assert len(raw) == 1 and checked.score == 0
    assert checked.payload['sourceCutMeasuredActionReview']['verdict'] == 'contradicted'
    parent_pose = {**pose, 'frames': [{**frame, 'sourceTimeSec': frame['sourceTimeSec'] + 10.}
                                    for frame in pose['frames']]}
    phase = {'required': True, 'passed': True, 'hasCompleteMajorCycle': True,
        'hasSingleMajorCycle': True, 'phaseSignalEvidence': {'resolved': True},
        'majorPhaseSequence': ['low', 'high', 'low'], 'sampleCount': 3,
        'maxFrameIndex': 1, 'edgeMarginFrameCount': 0}
    video = tmp_path / 'source.mp4'; video.write_bytes(b'actual source identity')
    def role_frames(actual_video, render_choices, output_dir):
        assert actual_video == video
        assert render_choices['roleTimes'] == {'start': 0., 'excursion': 1., 'return': 2.}
        return images
    monkeypatch.setattr(bake, 'source_cycle_role_frames', role_frames)
    context = bake.materialize_source_measured_action_context(video=video,pose=parent_pose,
        phase_metrics=phase,source_offset_seconds=10.,output_dir=tmp_path/'parent-context')
    assert context['choices']['roleTimes'] == {'start': 10., 'excursion': 11., 'return': 12.}
    assert context['hasHeadAnchorDetails'] is True
    assert context['sourceVideoSha256'] == hashlib.sha256(b'actual source identity').hexdigest()


@pytest.mark.parametrize('mode,phases', [
    ('return_to_start', ['stand ready', 'lower', 'reach depth', 'rise']),
    ('distinct_end_state', ['push up', 'row one side', 'row the other side', 'squat clean', 'overhead press']),
    ('alternating_pair', ['perform left side', 'perform right side']),
    ('stable_hold', ['maintain active support']),
    ('active_travel', ['sustain loaded travel']),
    ('representative_cycle', ['drive', 'recover', 'continue the cycle']),
])
def test_semantic_protocol_covers_completion_modes_without_phase_ids(mode, phases):
    target = {**contract(), 'completionMode': mode, 'requiredPhases': phases}
    requirements = source_requirements(target, [{'normalizedName': 'implement', 'minimumObjectCount': 1}])
    inventory = [{'id': f'{group}:{index}', 'sampling': group, 'timestampSeconds': float(index - 1)}
                 for group in ('uniform', 'motion') for index in range(1, len(phases) + 4)]
    schema = evidence_schema(requirements, inventory, semantic_labels=True)
    prompt = evidence_prompt(requirements, inventory, semantic_labels=True)
    assert 'phase_1' not in prompt and 'requirementId' not in prompt
    assert all('requirementId' not in row['properties']
               for row in schema['properties']['observations']['items']['oneOf'])
    original = supported(requirements, inventory)
    wire = semantic_reply(original, requirements)
    normalized = resolve_semantic_evidence(wire, requirements)
    assert normalized == original
    assert aggregate_evidence(normalized, requirements, inventory)['passed'] is True
    if len(phases) > 1:
        rows = [row for row in normalized['observations'] if row['requirementId'].startswith('phase_')]
        rows[0]['evidenceFrameIds'], rows[-1]['evidenceFrameIds'] = (
            rows[-1]['evidenceFrameIds'], rows[0]['evidenceFrameIds'])
        assert aggregate_evidence(normalized, requirements, inventory)['passed'] is False


@pytest.mark.parametrize('fault', ['unknown_label', 'duplicate', 'extra_field', 'legacy_id', 'missing_count'])
def test_semantic_protocol_cannot_launder_invalid_claims(fault):
    requirements = source_requirements(contract(), [{'normalizedName': 'implement', 'minimumObjectCount': 1}])
    inventory = frames()
    payload = semantic_reply(supported(requirements, inventory), requirements)
    if fault == 'unknown_label':
        payload['observations'][0]['requirement'] = 'a claim not supplied by code'
    elif fault == 'duplicate':
        payload['observations'].append(dict(payload['observations'][0]))
    elif fault == 'extra_field':
        payload['observations'][0]['invented'] = True
    elif fault == 'legacy_id':
        payload = supported(requirements, inventory)
    else:
        next(row for row in payload['observations'] if 'observedObjectCount' in row).pop('observedObjectCount')
    normalized = resolve_semantic_evidence(payload, requirements)
    assert aggregate_evidence(normalized, requirements, inventory)['passed'] is False


def test_semantic_claim_can_satisfy_phase_and_variant_without_duplicate_model_questions():
    target = {**contract(), 'requiredPhases': ['floor start', 'pull', 'catch', 'stand'],
              'variantQualifiers': ['floor start', 'front-rack catch']}
    requirements = source_requirements(target, [])
    inventory = [{'id': f'{group}:{index}', 'sampling': group, 'timestampSeconds': float(index - 1)}
                 for group in ('uniform', 'motion') for index in range(1, 8)]
    wire = semantic_reply(supported(requirements, inventory), requirements)
    schema = evidence_schema(requirements, inventory, semantic_labels=True)
    assert schema['properties']['observations']['minItems'] == len(requirements) - 1
    floor_start = next(row for row in schema['properties']['observations']['items']['oneOf']
                       if row['properties']['requirement']['enum'] == ['floor start'])
    assert floor_start['properties']['evidenceFrameIds']['maxItems'] == 1
    normalized = resolve_semantic_evidence(wire, requirements)
    assert aggregate_evidence(normalized, requirements, inventory)['passed'] is True
    rows = {row['requirementId']: row for row in normalized['observations']}
    assert rows['phase_1']['evidenceFrameIds'] == rows['variant_1']['evidenceFrameIds']
    repeated_phase = source_requirements({**target, 'requiredPhases': ['pull', 'pull']}, [])
    assert resolve_semantic_evidence(semantic_reply(supported(repeated_phase, inventory), repeated_phase),
                                     repeated_phase) == {'observations': []}


def test_structured_source_schema_uses_only_supplied_requirement_and_frame_ids():
    requirements, inventory = source_requirements(contract(), []), frames()
    schema = evidence_schema(requirements, inventory)
    rows = schema['properties']['observations']['items']['oneOf']
    row_schemas = {row['properties']['requirementId']['enum'][0]: row for row in rows}
    fields = row_schemas['action']['properties']
    assert list(row_schemas) == ['action', 'completion', 'clean_interval']
    assert fields['evidenceFrameIds']['items']['enum'] == [f['id'] for f in inventory]
    assert row_schemas['action']['properties']['evidenceFrameIds']['maxItems'] == 2
    assert 'observedObjectCount' not in row_schemas['action']['properties']
    assert 'observedObjectCount' not in row_schemas['completion']['properties']
    assert row_schemas['clean_interval']['properties']['evidenceFrameIds']['maxItems'] == 3
    assert row_schemas['clean_interval']['properties']['evidenceFrameIds']['items']['enum'] == [
        f['id'] for f in inventory if f['sampling'] == 'uniform']
    assert schema['additionalProperties'] is False


def test_structured_source_preserves_equipment_quantity_and_hold_completion():
    target = {**contract(), 'completionMode': 'stable_hold'}
    requirements = source_requirements(target, [{'normalizedName': 'dumbbell',
        'role': 'active_implement', 'minimumObjectCount': 2}])
    equipment = next(r for r in requirements if r['id'] == 'equipment_1')
    assert json.loads(equipment['description'])['minimumObjectCount'] == 2
    for use_labels in (False, True):
        rows = evidence_schema(requirements, frames(), semantic_labels=use_labels)['properties']['observations']['items']['oneOf']
        assert [row['required'].count('observedObjectCount') for row in rows] == [
            int('minimumObjectCount' in req) for req in requirements]
    payload = supported(requirements, frames())
    equipment_observation = next(r for r in payload['observations'] if r['requirementId'] == 'equipment_1')
    equipment_observation['observedObjectCount'] = 1
    assert 'equipment_quantity_unverified' in aggregate_evidence(payload, requirements, frames())['errors']
    equipment_observation['observedObjectCount'] = 2
    assert aggregate_evidence(payload, requirements, frames())['passed'] is True
    completion = next(r for r in requirements if r['id'] == 'completion')
    assert 'entry and release are not required' in completion['description']
    assert 'at the cited instants' in evidence_prompt(requirements, frames())
    equipment_observation['observedObjectCount'] = MAX_OBSERVED_OBJECT_COUNT + 1
    assert 'equipment_quantity_unverified' in aggregate_evidence(payload, requirements, frames())['errors']


def test_non_equipment_observed_count_is_non_authoritative_metadata():
    requirements, inventory = source_requirements(contract(), []), frames()
    payload = supported(requirements, inventory)
    for row in payload['observations']:
        row['observedObjectCount'] = 1
    result = aggregate_evidence(payload, requirements, inventory)
    assert result['passed'] is True
    assert all('observedObjectCount' not in row for row in result['observations'])


def test_return_to_start_completion_requires_three_distinct_source_times():
    target = {**contract(), 'completionMode': 'return_to_start'}
    requirements, inventory = source_requirements(target, []), frames()
    completion = next(row for row in requirements if row['id'] == 'completion')
    assert completion['minimumDistinctFrameCount'] == 3
    schema_rows = evidence_schema(requirements, inventory)['properties']['observations']['items']['oneOf']
    row_schema = next(row for row in schema_rows
                      if row['properties']['requirementId']['enum'] == ['completion'])
    assert row_schema['properties']['evidenceFrameIds']['maxItems'] == 3
    payload = supported(requirements, inventory)
    assert aggregate_evidence(payload, requirements, inventory)['passed'] is True
    completion_row = next(row for row in payload['observations'] if row['requirementId'] == 'completion')
    completion_row['evidenceFrameIds'] = ['motion:1', 'motion:3']
    result = aggregate_evidence(payload, requirements, inventory)
    assert 'sequence_evidence_missing' in result['errors']
    assert result['reviewStatus'] == 'incomplete'
    prompt = evidence_prompt(requirements, inventory)
    assert 'meaningful start, action excursion and return' in prompt


def test_retained_squat_inventory_uses_bounded_citations_and_uniform_only_clean_interval():
    target = {**contract(), 'completionMode': 'return_to_start',
              'definingAction': 'With the barbell supported across the upper back, lower the body by bending the hips and knees, then rise back to standing.',
              'requiredPhases': ['With the barbell supported across the upper back, lower the body by bending the hips and knees, then rise back to standing.']}
    roles = [
        {'normalizedName': 'barbell', 'role': 'active_implement', 'minimumObjectCount': 1},
        {'normalizedName': 'squat rack', 'role': 'support_surface', 'minimumObjectCount': 1},
    ]
    requirements = source_requirements(target, roles)
    inventory = [
        {'id': f'{group}:{index}', 'sampling': group, 'timestampSeconds': (index - 1) / 3}
        for group, count in (('uniform', 16), ('motion', 28))
        for index in range(1, count + 1)
    ]
    schema = evidence_schema(requirements, inventory)
    item_schema = schema['properties']['observations']['items']
    row_schemas = {row['properties']['requirementId']['enum'][0]: row for row in item_schema['oneOf']}
    action_cap = row_schemas['action']['properties']['evidenceFrameIds']['maxItems']
    clean_cap = sum(frame['sampling'] == 'uniform' for frame in inventory)
    assert action_cap == 2  # this retained contract has no separate phase requirement
    complex_requirements = source_requirements(
        {**target, 'requiredPhases': ['Pause at the bottom', 'Rise to standing']}, roles)
    complex_schema = evidence_schema(complex_requirements, inventory)
    complex_rows = {row['properties']['requirementId']['enum'][0]: row
                    for row in complex_schema['properties']['observations']['items']['oneOf']}
    assert complex_rows['action']['properties']['evidenceFrameIds']['maxItems'] == 4
    assert clean_cap == 16
    budget = evidence_response_token_budget(requirements, inventory)
    assert 256 <= budget < 1536
    prompt = evidence_prompt(requirements, inventory)
    assert 'every uniform frame ID and no motion frame IDs' in prompt

    payload = supported(requirements, inventory)
    by_id = {row['requirementId']: row for row in payload['observations']}
    by_id['action']['evidenceFrameIds'] = ['motion:1', 'motion:8']
    by_id['completion']['evidenceFrameIds'] = ['motion:3', 'motion:9', 'motion:16']
    by_id['clean_interval']['evidenceFrameIds'] = [f'uniform:{i}' for i in range(1, 17)]
    assert aggregate_evidence(payload, requirements, inventory)['passed'] is True

    by_id['action']['evidenceFrameIds'].append('motion:12')
    assert 'too_many_frame_references' in aggregate_evidence(payload, requirements, inventory)['errors']
    by_id['action']['evidenceFrameIds'].pop()
    by_id['clean_interval']['evidenceFrameIds'].append('motion:1')
    assert 'clean_interval_motion_frame_not_allowed' in aggregate_evidence(payload, requirements, inventory)['errors']


def test_retained_truncated_squat_response_is_incomplete_under_new_bounded_policy():
    retained = Path('build/exercise_motion/cut-search-20261023/live-production-v2/barbell-back-squat/workspace/'
        'barbell-back-squat-001-d9xf-fwge5m/source-review-cache/'
        '07a057efcdbdfd62e756c706b61467a08607a11866a0908e7eed37d594784a61/'
        'two_scale_source_validation.json')
    if not retained.is_file():
        pytest.skip('retained production failure artifact is not present')
    artifact = json.loads(retained.read_text(encoding='utf-8'))
    requirements, inventory = artifact['requirements'], artifact['frameInventory']
    raw = artifact['gates']['structuredEvidence']['rawResponse']
    assert len(inventory) == 44
    assert sum(frame['sampling'] == 'uniform' for frame in inventory) == 16
    assert sum(frame['sampling'] == 'motion' for frame in inventory) == 28
    assert bake.extract_json_object(raw) is None
    assert aggregate_evidence(None, requirements, inventory)['reviewStatus'] == 'incomplete'
    rows = evidence_schema(requirements, inventory)['properties']['observations']['items']['oneOf']
    row_schemas = {row['properties']['requirementId']['enum'][0]: row for row in rows}
    equipment = [json.loads(row['description']) for row in artifact['requirements']
                 if str(row['id']).startswith('equipment_')]
    requirements = source_requirements(artifact['exerciseMotionContract'], equipment)
    rows = evidence_schema(requirements, inventory)['properties']['observations']['items']['oneOf']
    row_schemas = {row['properties']['requirementId']['enum'][0]: row for row in rows}
    assert row_schemas['action']['properties']['evidenceFrameIds']['maxItems'] == 2
    assert row_schemas['equipment_1']['properties']['evidenceFrameIds']['maxItems'] == 1
    assert row_schemas['equipment_2']['properties']['evidenceFrameIds']['maxItems'] == 1
    assert row_schemas['clean_interval']['properties']['evidenceFrameIds']['maxItems'] == 16
    assert row_schemas['completion']['properties']['evidenceFrameIds']['maxItems'] == 3
    assert evidence_response_token_budget(requirements, inventory) < 1536


def test_retained_complete_squat_response_ignores_non_equipment_count_fields():
    retained = Path('build/exercise_motion/cut-search-20261023/live-production-v2/barbell-back-squat/workspace/'
        'barbell-back-squat-001-d9xf-fwge5m/source-review-cache/'
        'd8805811563bc86ad1d189c8ecc88ac1cad50b8ab6bc69c3f792615577599ba1/'
        'two_scale_source_validation.json')
    if not retained.is_file():
        pytest.skip('retained production response artifact is not present')
    artifact = json.loads(retained.read_text(encoding='utf-8'))
    requirements, inventory = artifact['requirements'], artifact['frameInventory']
    response = artifact['gates']['structuredEvidence']['response']
    result = aggregate_evidence(response, requirements, inventory)
    assert result['errors'] == []
    assert result['reviewStatus'] == 'passed'
    assert all('observedObjectCount' not in row for row in result['observations']
               if not str(row['requirementId']).startswith('equipment_'))


def test_structured_source_unresolved_visual_evidence_does_not_repeat_question(tmp_path, monkeypatch):
    from exercise_motion_pkg import source_review_preflight as preflight
    item = bake.RankedCandidate(0, 0, 'high-pull', 'High Pull', 'high-pull', {'videoId': 'id'})
    request = SimpleNamespace(two_scale_source_validation=True, workspace=tmp_path)
    monkeypatch.setattr(bake, 'read_basic_video_metadata', lambda path: SimpleNamespace(duration_seconds=3.))
    monkeypatch.setattr(bake, 'final_output_source_contact_sheets', lambda *a, **k: [])
    monkeypatch.setattr(bake, 'pre_reconstruction_exact_source_phase_reference_metrics', lambda item: {})
    monkeypatch.setattr(bake, 'validate_source_pose_endpoints_against_contract', lambda *a, **k: {})
    calls = []
    def validate(*args, **kwargs):
        calls.append(True)
        return {'sourceEvidencePolicyVersion': 1, 'passed': False, 'reviewStatus': 'incomplete',
                'gates': {'structuredEvidence': {'errors': [], 'unresolvedRequirementIds': ['action']}}}
    monkeypatch.setattr(bake, 'validate_two_scale_source_with_caption_images', validate)
    with pytest.raises(preflight.SourceReviewIncomplete, match='expand'):
        preflight.review_prepared_source(item, request=request, selected_video=tmp_path / 'video.mp4',
            contract=contract(), caption_images=lambda **kwargs: '{}')
    assert len(calls) == 1


def make_sheet(tmp_path, name):
    directory = tmp_path / name
    directory.mkdir()
    sheet = directory / 'contact_sheet_01.jpg'
    sheet.write_bytes(b'supplied image')
    (directory / 'contact_sheet_evidence.json').write_text(json.dumps({'sheets': {sheet.name: {
        'sha256': hashlib.sha256(sheet.read_bytes()).hexdigest(),
        'frames': [{'number': i, 'timestampSeconds': i - 1} for i in (1, 2, 3)],
    }}}))
    return sheet


def test_structured_source_inventory_rejects_changed_image(tmp_path):
    sheet = make_sheet(tmp_path, 'uniform')
    assert len(evidence_inventory({'uniform': [sheet]})) == 3
    sheet.write_bytes(b'changed')
    with pytest.raises(ValueError, match='differs'):
        evidence_inventory({'uniform': [sheet]})


def test_structured_source_manifest_matches_rendered_tiles(tmp_path):
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    from exercise_motion_pkg.segment_detection import build_frame_contact_sheets
    images = []
    for index in range(3):
        path = tmp_path / f'frame_{index}.jpg'
        assert cv2.imwrite(str(path), np.full((80, 80, 3), index * 80, dtype=np.uint8))
        images.append(path)
    sheets = build_frame_contact_sheets(frame_paths=images, timestamps=[0., .2, .6],
        output_dir=tmp_path / 'sheets', columns=2, tile_width=160, frames_per_sheet=2,
        jpeg_quality=90, sequence_labels=True)
    inventory = evidence_inventory({'uniform': sheets})
    assert [(f['tileNumber'], f['timestampSeconds'], f['image']) for f in inventory] == [
        (1, 0., 1), (2, .2, 1), (3, .6, 2)]
    images[-1].write_bytes(b'corrupt')
    assert build_frame_contact_sheets(frame_paths=images, timestamps=[0., .2, .6],
        output_dir=tmp_path / 'broken', columns=2, tile_width=160, frames_per_sheet=2,
        jpeg_quality=90) == []


@pytest.mark.parametrize('answer', ['supported', 'old_high_pull_prose', 'endpoint_conflict',
                                  'missing_sequence', 'missing_coverage', 'unknown_frame',
                                  'unresolved', 'copied_identity', 'missing_count', 'phase_overlap',
                                  'uniform_choice', 'mixed_uniform_choice', 'singleton',
                                  'mixed_repetitions', 'sequence_missing', 'sequence_occluded',
                                  'sequence_unsupported', 'sequence_copied_identity'])
def test_structured_source_production_uses_request_owned_requirements(tmp_path, monkeypatch, answer):
    uniform, motion = make_sheet(tmp_path, 'uniform'), make_sheet(tmp_path, 'motion')
    target = contract()
    target['definingAction'] = 'Move the implement outward and return.'
    target['requiredPhases'] = ['Move outward', 'Return']
    item = SimpleNamespace(exercise_name='Clean Grip High Pull', candidate_workspace=tmp_path, candidate={})
    video = tmp_path / 'source.mp4'
    video.write_bytes(b'caller fixture')
    monkeypatch.setattr(bake, 'final_output_source_video_window',
                        lambda *a: (video, bake.DetectionWindow(0, 0., 2.)))
    monkeypatch.setattr(bake, 'final_output_motion_contact_sheets', lambda *a, **k: [motion])
    monkeypatch.setattr(bake, 'resolve_two_scale_exercise_motion_contract', lambda *a, **k: (target, None, None))
    monkeypatch.setattr(bake, 'validate_source_pose_endpoints_against_contract', lambda *a, **k: {
        'available': answer == 'endpoint_conflict', 'passed': answer != 'endpoint_conflict'})
    calls = []
    def caption(**kwargs):
        calls.append(kwargs)
        assert kwargs['frame_paths'] == [uniform, motion]
        assert kwargs['response_schema']['additionalProperties'] is False
        assert 'Audit only' not in kwargs['prompt']
        if answer == 'old_high_pull_prose':
            return json.dumps({'corroboratedConflict': False, 'targetIdentitySupported': 'false',
                               'corroboratedContradictions': ['deadlift; must start at thighs']})
        requirements = source_requirements(target, bake.two_scale_equipment_role_requirements(item.exercise_name, target))
        inventory = evidence_inventory({'uniform': [uniform], 'motion': [motion]})
        if 'same_execution' in kwargs['response_schema']['properties']:
            assert 'ONE execution' in kwargs['prompt']
            value = {key: 'observed' for key in kwargs['response_schema']['required']}
            if answer == 'sequence_missing':
                value.pop('completion_observed')
            elif answer == 'sequence_occluded':
                value['unoccluded'] = 'unclear'
            elif answer == 'sequence_unsupported':
                value['phase_actions_observed'] = 'not_observed'
            elif answer == 'sequence_copied_identity':
                value['executionId'] = 'model-invented'
            return json.dumps(value)
        requirement = requirements[len(calls) - 1]
        assert 'requirement' not in kwargs['response_schema']['properties']
        assert 'requirementId' not in kwargs['response_schema']['properties']
        assert 'Selected requirement: ' in kwargs['prompt']
        row = dict(supported(requirements, inventory)['observations'][len(calls) - 1])
        row.pop('requirementId')
        if requirement['id'] == 'phase_1':
            row['evidenceFrameIds'] = ['motion:1', 'motion:2']
        elif requirement['id'] == 'phase_2':
            row['evidenceFrameIds'] = ['motion:2', 'motion:3']
        if answer == 'singleton' and requirement['id'].startswith('phase_'):
            row['evidenceFrameIds'] = ['motion:2']
        if answer == 'mixed_repetitions' and requirement['id'] == 'phase_2':
            row['evidenceFrameIds'] = ['motion:3']
        if answer == 'copied_identity':
            row['requirementId'] = 'action'
        if answer == 'missing_sequence' and requirement['id'] == 'completion':
            row['evidenceFrameIds'] = row['evidenceFrameIds'][:1]
        if answer == 'missing_coverage' and requirement['id'] == 'clean_interval':
            row['evidenceFrameIds'] = row['evidenceFrameIds'][:1]
        if answer == 'unknown_frame':
            row['evidenceFrameIds'] = ['not-an-exposure']
        if answer == 'unresolved':
            row['verdict'] = 'unresolved'
        if answer == 'missing_count':
            row.pop('observedObjectCount', None)
        if answer == 'phase_overlap' and requirement['id'].startswith('phase_'):
            row['evidenceFrameIds'] = ['uniform:1', 'uniform:3']
        if answer in {'uniform_choice', 'mixed_uniform_choice'} and requirement['id'] == 'clean_interval':
            row['evidenceFrameIds'] = ['all_uniform_samples']
            if answer == 'mixed_uniform_choice':
                row['evidenceFrameIds'].append('uniform:1')
        return json.dumps(row)
    result = bake.validate_two_scale_source_with_caption_images(item, uniform_sheet_paths=[uniform],
        output_dir=tmp_path / 'review', caption_images=caption, exercise_motion_contract=target)
    assert 'requirements' in result, result
    sequence = result['gates']['structuredEvidence']['correction']['executionSequence']
    assert len(calls) == len(result['requirements']) + int(sequence['attempted'])
    assert result['passed'] is (answer in {'supported', 'uniform_choice'})
    if answer in {'supported', 'uniform_choice'}:
        assert sequence['passed']
        assert len(sequence['executionEvidenceSha256']) == 64
        assert sequence['boundEvidence']['phases'][0]['frames'][1]['id'] == 'motion:2'
    if answer == 'old_high_pull_prose':
        assert result['reviewStatus'] == 'incomplete'
        assert bake.two_scale_source_validation_needs_repair(result) is False
        assert bake.cache_repaired_source_review(result, {'valid': True, 'resolved': True}) is False
    elif answer == 'endpoint_conflict':
        assert result['rejectionReasons'] == ['two_scale_source_pose_contract_mismatch']
    elif answer not in {'supported', 'uniform_choice'}:
        assert result['reviewStatus'] == 'incomplete'


@pytest.mark.parametrize('fault', [
    None, 'legacy_uniform', 'missing_uniform_verdict', 'missing_context_verdict',
    'filler', 'unknown', 'action_mismatch', 'changed_uniform', 'changed_context',
    'changed_source', 'invalid_anchor',
])
def test_clean_interval_adjudication_through_source_review(tmp_path, monkeypatch, fault):
    from exercise_motion_pkg.ffmpeg_utils import resolve_ffmpeg_path

    ffmpeg = resolve_ffmpeg_path()
    if ffmpeg is None:
        pytest.skip('strict exposure decoding requires ffmpeg')
    video = tmp_path / 'source.mp4'
    subprocess.run([ffmpeg, '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=128x96:rate=20:duration=2', '-c:v', 'mpeg4', str(video)], check=True)
    window = bake.DetectionWindow(0, 0., 2.)
    if fault == 'legacy_uniform':
        uniform_paths = [make_sheet(tmp_path, 'uniform')]
    else:
        uniform_paths = bake.render_strict_uniform_source_sheets(
            video_path=video, window=window, output_dir=tmp_path / 'uniform', frame_count=5)
        assert uniform_paths
    motion = make_sheet(tmp_path, 'motion')
    target = contract()
    target['definingAction'] = 'Move the implement outward.'
    item = SimpleNamespace(exercise_name='Clean Grip High Pull', candidate_workspace=tmp_path, candidate={})
    monkeypatch.setattr(bake, 'final_output_source_video_window', lambda *a: (video, window))
    monkeypatch.setattr(bake, 'final_output_motion_contact_sheets', lambda *a, **k: [motion])
    monkeypatch.setattr(bake, 'resolve_two_scale_exercise_motion_contract', lambda *a, **k: (target, None, None))
    monkeypatch.setattr(bake, 'validate_source_pose_endpoints_against_contract',
                        lambda *a, **k: {'available': False})
    requirements = source_requirements(target, bake.two_scale_equipment_role_requirements(item.exercise_name, target))
    inventory = evidence_inventory({'uniform': uniform_paths, 'motion': [motion]},
                                   uniform_source=(video, 0., 2.))
    initial_rows = iter(supported(requirements, inventory)['observations'])
    judgments = []

    def caption(**kwargs):
        fields = kwargs['response_schema']['properties']
        if 'disputed_interval' not in fields:
            row = dict(next(initial_rows))
            if row.pop('requirementId') == 'clean_interval':
                row.update(verdict='contradicted', evidenceFrameIds=[
                    'motion:2' if fault == 'invalid_anchor' else 'uniform:3'])
                if fault == 'changed_uniform':
                    uniform_paths[0].write_bytes(b'changed after initial review')
                elif fault == 'changed_source':
                    video.write_bytes(b'different source after initial review')
            return json.dumps(row)
        judgments.append(kwargs)
        assert kwargs['frame_paths'][:len(uniform_paths)] == uniform_paths
        assert 'not continuous footage' in kwargs['prompt']
        answer = {key: ['exercise_content'] * fields[key]['minItems']
                  for key in ('uniform_samples', 'chronological_samples')}
        answer['disputed_interval'] = 'clean'
        if fault == 'missing_uniform_verdict':
            answer['uniform_samples'].pop()
        elif fault == 'missing_context_verdict':
            answer['chronological_samples'].pop()
        elif fault in ('filler', 'unknown', 'action_mismatch'):
            answer['chronological_samples'][0] = fault
        elif fault == 'changed_context':
            kwargs['frame_paths'][-1].write_bytes(b'changed after binding')
        return json.dumps(answer)

    result = bake.validate_two_scale_source_with_caption_images(
        item, uniform_sheet_paths=uniform_paths, output_dir=tmp_path / 'review',
        caption_images=caption, exercise_motion_contract=target)
    assert result['passed'] is (fault is None), result
    assert len(judgments) == (0 if fault in (
        'legacy_uniform', 'changed_uniform', 'changed_source', 'invalid_anchor') else 1)
    gate = result['gates']['structuredEvidence']
    if fault == 'invalid_anchor':
        assert gate['reviewStatus'] == 'incomplete'
        assert 'cleanInterval' not in gate['correction']
        return
    receipt = gate['correction']['cleanInterval']
    assert receipt['initialObservation']['verdict'] == 'contradicted'
    if not judgments:
        assert receipt['reason'] == ('strict_uniform_exposure_binding_unavailable'
                                     if fault == 'legacy_uniform' else 'sampled_exposure_binding_failed')
    if fault is None:
        bound = receipt['boundEvidence']
        assert bound['contract'] == target
        uniform_ordinals = [row['ordinal'] for row in bound['uniformSamples']]
        context_ordinals = [row['ordinal'] for row in bound['chronologicalSamples']]
        assert uniform_ordinals == [0, 10, 20, 30, 39]
        assert context_ordinals == sorted(set(context_ordinals))
        assert (context_ordinals[0], context_ordinals[-1]) == (10, 30)
        assert len(context_ordinals) < 21  # sampled context, not every decoded exposure
        assert bound['attachmentSha256'] == [hashlib.sha256(path.read_bytes()).hexdigest()
                                            for path in judgments[0]['frame_paths']]
        assert all(row['sourceVideoSha256'] == bound['sourceVideoSha256']
                   for row in bound['uniformSamples'] + bound['chronologicalSamples'])
        assert gate['response'] != gate['initialResponse']
    else:
        assert gate['response'] == gate['initialResponse']
        assert gate['contradictedRequirementIds'] == ['clean_interval']


@pytest.mark.parametrize('reference_kind', [
    'path', 'embedded', 'final_validator_handoff',
    'durable_final_validator_handoff', 'durable_wrong_video',
])
def test_measured_cycle_production_separates_semantic_questions_and_keeps_canonical_evidence(tmp_path, monkeypatch, reference_kind):
    uniform, motion = make_sheet(tmp_path, 'uniform'), make_sheet(tmp_path, 'motion')
    video = tmp_path / 'selected.mp4'
    video.write_bytes(b'exact source')
    target = {**contract(), 'movementType': 'repetition', 'completionMode': 'return_to_start',
              'requiredPhases': ['lower', 'rise']}
    item = SimpleNamespace(exercise_name='Cyclic action', candidate_workspace=tmp_path,
                           candidate={}, source_review_video_path=video)
    choices = {'roleFrameIds': {'start': 'uniform:1', 'excursion': 'uniform:2', 'return': 'uniform:3'},
               'spanChoices': [{'frameIds': ['uniform:1', 'uniform:2']},
                               {'frameIds': ['uniform:2', 'uniform:3']}]}
    role_images = [tmp_path / f'role-{role}.jpg' for role in ('start', 'excursion', 'return')]
    for path in role_images:
        path.write_bytes(path.name.encode())
    monkeypatch.setattr(bake, 'final_output_source_video_window',
                        lambda *a: (video, bake.DetectionWindow(index=0, start_seconds=0., end_seconds=2.)))
    monkeypatch.setattr(bake, 'final_output_motion_contact_sheets', lambda *a, **k: [motion])
    monkeypatch.setattr(bake, 'resolve_two_scale_exercise_motion_contract', lambda *a, **k: (target, None, None))
    monkeypatch.setattr(bake, 'validate_source_pose_endpoints_against_contract', lambda *a, **k: {'available': True, 'passed': True})
    pose = {'frames': [{}, {}, {}]}
    monkeypatch.setattr(bake, 'load_verified_source_pose_reference', lambda *a: pose)
    def remeasure(verified_pose, *, exercise_name, ranking_payload):
        assert verified_pose['frames'] == pose['frames']
        assert exercise_name == item.exercise_name
        assert ranking_payload == {'exerciseMotionContract': target}
        return {'sampleCount': 2, 'sampleFrameIndices': [0, 2]}
    monkeypatch.setattr(bake, 'full_repetition_phase_completeness_metrics_from_source_pose_payload', remeasure)
    monkeypatch.setattr('exercise_motion_pkg.source_evidence.return_cycle_evidence_choices',
                        lambda *args, native_observation_times=None: choices)
    monkeypatch.setattr(bake, 'source_cycle_role_frames', lambda *a: role_images)
    calls = []
    def caption(**kwargs):
        calls.append(kwargs)
        assert 'phase_1' not in kwargs['prompt'] and 'cycle_span_1' not in kwargs['prompt']
        if 'same_execution' in kwargs['response_schema']['properties']:
            return json.dumps({key: 'observed' for key in kwargs['response_schema']['required']})
        if reference_kind == 'durable_wrong_video':
            assert 'earlier_interval_action' not in kwargs['response_schema'].get('properties', {})
            return json.dumps({'observations': []})
        if 'observations' not in kwargs['response_schema']['properties']:
            assert kwargs['frame_paths'] == role_images
            assert target['definingAction'] in kwargs['prompt']
            return json.dumps({'earlier_interval_action': 'rise', 'later_interval_action': 'lower',
                               'reviewed_action_visibility': 'supported'})
        assert kwargs['frame_paths'] == [uniform]
        assert 'Interpret the defining action cyclically too' in kwargs['prompt']
        requirements = source_requirements(target, bake.two_scale_equipment_role_requirements(item.exercise_name, target))
        semantic = [row for row in requirements if row['id'] not in {'action', 'completion'}
                    and not row['id'].startswith('phase_')]
        payload = supported(semantic, evidence_inventory({'uniform': [uniform]}))
        for row in payload['observations']:
            if row['requirementId'] != 'clean_interval':
                row['evidenceFrameIds'] = ['uniform:1', 'uniform:2'] if row['requirementId'] == 'action' else ['uniform:1']
        return json.dumps(payload)
    class Reviewer:
        settings = SimpleNamespace(llama_cpp_model='test-vision-' + reference_kind)
        def caption(self, **kwargs):
            return caption(**kwargs)
    reviewer = Reviewer()
    phase_metrics = {'sourceVideoPath': str(video), 'sourcePoseReferencePath': str(tmp_path / 'pose.json'),
                     'sampleCount': 2}
    if reference_kind != 'path':
        phase_metrics.pop('sourcePoseReferencePath')
        phase_metrics.update(_sourcePoseReference=pose,
                             sourceVideoSha256=hashlib.sha256(video.read_bytes()).hexdigest())
    if reference_kind.startswith('durable_'):
        # Durable selections resolve the reviewed video through retained provenance,
        # without candidate_workspace/input or an explicit source_review_video_path.
        item.source_review_video_path = None
    if reference_kind == 'durable_wrong_video':
        wrong_video = tmp_path / 'other.mp4'
        wrong_video.write_bytes(b'other source')
        phase_metrics['sourceVideoPath'] = str(wrong_video)
        phase_metrics['sourceVideoSha256'] = hashlib.sha256(wrong_video.read_bytes()).hexdigest()
    if reference_kind == 'final_validator_handoff' or reference_kind.startswith('durable_'):
        public_phase = {key: value for key, value in phase_metrics.items() if not key.startswith('_')}
        reviewed = []
        original_review = bake.validate_two_scale_source_with_caption_images
        class ReviewReached(Exception):
            pass
        def review(*args, **kwargs):
            reviewed.append(original_review(*args, **kwargs))
            raise ReviewReached()
        with monkeypatch.context() as patch:
            patch.setattr(bake, 'final_output_source_contact_sheets', lambda *a, **k: [uniform])
            patch.setattr(bake, 'final_output_validation_artifact_slug', lambda *a: 'handoff')
            patch.setattr(bake, 'read_basic_video_metadata', lambda *a: SimpleNamespace(duration_seconds=2.))
            patch.setattr(bake, 'pre_reconstruction_exact_source_phase_reference_metrics', lambda *a: {})
            patch.setattr(bake, 'validate_two_scale_source_with_caption_images', review)
            with pytest.raises(ReviewReached):
                bake.validate_final_output_with_caption_images(
                    item, bake.LoopRanking(score=1., reasons=[], payload={'exerciseMotionContract': target}),
                    request=SimpleNamespace(two_scale_source_validation=True), caption_images=reviewer.caption,
                    deterministic_metrics={'sourceVideoFullRepetitionPhaseCompletenessMetrics': public_phase,
                                           '_sourcePoseReference': pose})
        assert not any(key.startswith('_') for key in public_phase)
        result = reviewed[0]
        if reference_kind == 'durable_wrong_video':
            assert result['passed'] is False
            assert result.get('sourceCycleEvidenceChoices') is None
            assert all('earlier_interval_action' not in call['response_schema'].get('properties', {})
                       for call in calls)
            return
    else:
        result = bake.validate_two_scale_source_with_caption_images(item, uniform_sheet_paths=[uniform],
            output_dir=tmp_path / 'review', caption_images=reviewer.caption, exercise_motion_contract=target,
            source_phase_metrics=phase_metrics)
    assert result['passed'] is True
    assert len(calls) == 3
    gate = result['gates']['structuredEvidence']
    assert bake.extract_json_object(gate['rawResponse']) == gate['response']
    assert gate['correction']['mode'] == 'measured_cycle_semantics'
    assert gate['correction']['attempted'] is False
    if reference_kind == 'final_validator_handoff' or reference_kind.startswith('durable_'):
        return
    cached = bake.validate_two_scale_source_with_caption_images(item, uniform_sheet_paths=[uniform],
        output_dir=tmp_path / 'review', caption_images=reviewer.caption, exercise_motion_contract=target,
        source_phase_metrics=phase_metrics)
    assert cached['sourceReviewCache']['cacheHit'] is True
    # Losing the aggregate receipt must not force the two retained judgments to repeat.
    Path(cached['sourceReviewCache']['checkpoint']).unlink()
    recovered = bake.validate_two_scale_source_with_caption_images(item, uniform_sheet_paths=[uniform],
        output_dir=tmp_path / 'review', caption_images=reviewer.caption, exercise_motion_contract=target,
        source_phase_metrics=phase_metrics)
    assert recovered['passed'] is True
    assert len(calls) == 3


@pytest.mark.parametrize('emits_frame', [True, False])
def test_source_frame_seek_preserves_last_exposure_and_commits_only_new_images(tmp_path, monkeypatch, emits_frame):
    from types import SimpleNamespace
    from exercise_motion_pkg import segment_detection

    timestamp = 133 / (30000 / 1001)
    output = tmp_path / 'frames'
    output.mkdir()
    previous = output / 'frame_01.jpg'
    previous.write_bytes(b'previous valid evidence')
    monkeypatch.setattr(segment_detection, 'resolve_ffmpeg_path', lambda: 'ffmpeg')

    def extract(command, **kwargs):
        seek = float(command[command.index('-ss') + 1])
        assert 0 <= timestamp - seek < 1e-6
        if emits_frame:
            Path(command[-1]).write_bytes(b'current exposure')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(segment_detection.subprocess, 'run', extract)
    result = segment_detection.extract_window_frames_with_ffmpeg(
        video_path=tmp_path / 'video.mp4', times=[timestamp], max_frame_width=960,
        output_dir=output,
    )
    assert result == ([previous] if emits_frame else [])
    assert previous.read_bytes() == (b'current exposure' if emits_frame else b'previous valid evidence')


def test_cycle_role_frames_cache_invalidates_source_and_does_not_keep_partial_extraction(tmp_path, monkeypatch):
    video = tmp_path / 'source.mp4'
    video.write_bytes(b'source A')
    choices = {'roleTimes': {'start': 0., 'excursion': 1., 'return': 2.}}
    calls = []
    def extract(**kwargs):
        calls.append(kwargs)
        assert kwargs['output_dir'].is_dir()
        paths = [kwargs['output_dir'] / f'frame-{index}.jpg' for index in range(3)]
        for path in paths:
            path.write_bytes(video.read_bytes() + path.name.encode())
        return paths[:2] if len(calls) == 1 else paths
    monkeypatch.setattr(bake, 'extract_window_frames_with_ffmpeg', extract)
    with pytest.raises(ValueError, match='all be extracted'):
        bake.source_cycle_role_frames(video, choices, tmp_path / 'roles')
    paths = bake.source_cycle_role_frames(video, choices, tmp_path / 'roles')
    assert len(paths) == 3
    assert bake.source_cycle_role_frames(video, choices, tmp_path / 'roles') == paths
    assert len(calls) == 2
    video.write_bytes(b'source B')
    bake.source_cycle_role_frames(video, choices, tmp_path / 'roles')
    assert len(calls) == 3
    paths[0].write_bytes(b'corrupt')
    bake.source_cycle_role_frames(video, choices, tmp_path / 'roles')
    assert len(calls) == 4


@pytest.mark.parametrize('source_case', ['exact', 'child', 'mismatched_hash', 'malformed_reference'])
def test_final_source_review_owns_exact_phase_timing_even_for_rendered_crop(tmp_path, monkeypatch, source_case):
    video = tmp_path / 'selected.mp4'
    video.write_bytes(b'exact source bytes')
    reference = tmp_path / 'pose.json'
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    reference.write_text(json.dumps({'sourceVideoSha256': digest,
        'pose': {'frames': [], 'sourcePoseEvidenceAudit': {'policyVersion': 1}}}))
    exact = {'passed': True, 'sourceVideoSha256': digest, 'sourcePoseReferencePath': str(reference)}
    if source_case == 'mismatched_hash':
        exact['sourceVideoSha256'] = '0' * 64
    if source_case == 'malformed_reference':
        reference.write_text('{}')
    cropped = {'passed': True, 'sampleCount': 16}
    item = SimpleNamespace(candidate_workspace=tmp_path, loop_index=0)
    monkeypatch.setattr(bake, 'final_output_validation_artifact_slug', lambda _: 'test')
    monkeypatch.setattr(bake, 'final_output_source_contact_sheets', lambda *a, **k: [])
    monkeypatch.setattr(bake, 'exercise_motion_contract_for_review_item', lambda *a: {})
    monkeypatch.setattr(bake, 'final_output_source_video_window', lambda _: (
        video, bake.DetectionWindow(0, .1 if source_case == 'child' else 0., 2.)))
    monkeypatch.setattr(bake, 'read_basic_video_metadata', lambda _: SimpleNamespace(duration_seconds=2.))
    monkeypatch.setattr(bake, 'pre_reconstruction_exact_source_phase_reference_metrics', lambda _: exact)
    received = []
    class CapturedSourceReview(Exception):
        pass
    def source_review(*a, **kwargs):
        received.append(kwargs['source_phase_metrics'])
        raise CapturedSourceReview
    monkeypatch.setattr(bake, 'validate_two_scale_source_with_caption_images', source_review)
    with pytest.raises(CapturedSourceReview):
        bake.validate_final_output_with_caption_images(item, SimpleNamespace(),
            request=SimpleNamespace(two_scale_source_validation=True), caption_images=lambda **k: pytest.fail('provider called'),
            deterministic_metrics={'sourceVideoFullRepetitionPhaseCompletenessMetrics': cropped})
    assert received == [exact if source_case == 'exact' else cropped]
    assert cropped == {'passed': True, 'sampleCount': 16}
def test_paired_cycle_semantics_requires_each_action_and_distinct_observed_sides():
    from exercise_motion_pkg.source_evidence import (
        paired_cycle_semantic_question, resolve_paired_cycle_semantics)
    requirements = [{'id': 'action', 'description': 'Raise diagonally and reverse the path.'},
                    {'id': 'phase_1', 'description': 'Raise'},
                    {'id': 'phase_2', 'description': 'Return'},
                    {'id': 'variant_1', 'description': 'Perform on both sides.'}]
    prompt, schema = paired_cycle_semantic_question(requirements)
    assert requirements[0]['description'] in prompt
    assert requirements[-1]['description'] in prompt
    answer = {f'{member}_{interval}_action': action
              for member in ('first', 'second')
              for interval, action in (('earlier', 'Raise'), ('later', 'Return'))}
    answer.update(first_action_visibility='supported', second_action_visibility='supported',
                  variant_1='supported', required_side_coverage='distinct_required_sides')
    assert set(answer) == set(schema['properties'])
    assert resolve_paired_cycle_semantics(answer, requirements)['passed']
    for status in ('contradicted', 'unresolved'):
        assert not resolve_paired_cycle_semantics({**answer, 'variant_1': status}, requirements)['passed']
    assert not resolve_paired_cycle_semantics(
        {key: value for key, value in answer.items() if key != 'variant_1'}, requirements)['passed']
    for coverage in ('same_side', 'unresolved', 'not_required'):
        assert not resolve_paired_cycle_semantics({**answer, 'required_side_coverage': coverage}, requirements)['passed']
    assert not resolve_paired_cycle_semantics({**answer, 'second_later_action': 'unresolved'}, requirements)['passed']
    assert not resolve_paired_cycle_semantics(None, requirements)['passed']


def test_paired_grip_requires_blind_evidence_at_returns_for_sustained_grip():
    from exercise_motion_pkg.source_evidence import paired_cycle_requirements, resolve_paired_cycle_semantics

    action = "Hold dumbbells with palms up throughout. Raise and return on alternating sides."
    contract = {"completionMode": "alternating_pair", "definingAction": action,
                "motionContext": {"exerciseDefinition": {"definingAction": action}}}
    requirements = paired_cycle_requirements(contract)
    answer = {f"{side}_{part}_action": role for side in ("first", "second")
              for part, role in (("earlier", "prescribed excursion"), ("later", "prescribed return"))}
    answer.update(first_action_visibility="supported", second_action_visibility="supported",
                  required_side_coverage="distinct_required_sides")
    assert not resolve_paired_cycle_semantics(answer, requirements)["passed"]
    answer["restingGrip"] = dict.fromkeys(("initial", "between", "final"), "palms_forward_or_up")
    assert resolve_paired_cycle_semantics(answer, requirements)["passed"]
    for grip in ("palms_in_toward_thighs", "obscured_or_uncertain"):
        answer["restingGrip"]["between"] = grip
        assert not resolve_paired_cycle_semantics(answer, requirements)["passed"]


def test_alternating_review_uses_ordered_roles_without_inventing_reviewed_phases():
    from exercise_motion_pkg.source_evidence import (
        paired_cycle_requirements, paired_cycle_semantic_question, resolve_paired_cycle_semantics)
    action = 'Raise and return one arm, then the opposite arm.'
    contract = {'definingAction': action, 'completionMode': 'alternating_pair',
                'requiredPhasesAuthority': 'contract_proposal',
                'requiredPhases': ['stand', 'raise', 'lower', 'switch', 'return'],
                'motionContext': {'exerciseDefinition': {'definingAction': action}}}
    requirements = paired_cycle_requirements(contract)
    prompt, schema = paired_cycle_semantic_question(requirements)
    assert action in prompt and 'stand' not in prompt
    first, second, _ = schema['properties']['first_earlier_action']['enum']
    answer = {f'{member}_{part}_action': role for member in ('first', 'second')
              for part, role in (('earlier', first), ('later', second))}
    answer.update(first_action_visibility='supported', second_action_visibility='supported',
                  required_side_coverage='distinct_required_sides')
    assert resolve_paired_cycle_semantics(answer, requirements)['passed']
    for changes in ({'required_side_coverage': 'same_side'},
                    {'second_earlier_action': second, 'second_later_action': first}):
        assert not resolve_paired_cycle_semantics({**answer, **changes}, requirements)['passed']
