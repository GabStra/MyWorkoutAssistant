import json

import pytest

from exercise_library_generator_pkg import generator as g, movement_identity as identity, publication


def test_single_verdict_cannot_rebind_or_fill_batch():
    raw = '{"decision":"KEEP"}'
    assert g._review_results(raw, {'R': {}}, 'audit')['R']['reference'] == 'R'
    with pytest.raises(ValueError):
        g._review_results(raw, {'R': {}, 'S': {}}, 'audit')
    with pytest.raises(ValueError):
        g._review_results('{"reference":"S","decision":"KEEP"}', {'R': {}}, 'audit')


def test_name_and_cues_read_independently_only_if_needed(monkeypatch):
    calls = []

    def respond(client, messages, **kwargs):
        data = json.loads(messages[-1]['content'])
        calls.append(set(data))
        return json.dumps(dict(grip='supinated' if 'name' in data else 'pronated',
                               placement='unspecified')), None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', respond)
    rows = [dict(id=k, name=k, planningProfile=dict(inferred=dict(setupCue='Start', executionCue='Move')))
            for k in ('a', 'b', 'c')]
    report = dict(physicalIdentities={'a': dict(position='hanging', grip='supinated'),
                                      'b': dict(position='hanging', grip='pronated')})
    records = identity.requirements(rows, {}, report, None, 1, None)
    assert calls == [{'name'}, {'name'}, {'setupCue', 'executionCue'}]
    assert 'c' not in records
    assert not identity.requirement_gaps(records['a'])
    assert identity.requirement_gaps(records['b'])
    assert identity.requirement_gaps(dict(required=dict(placement='behind_legs'), observed=None))


def test_absent_spatial_reading_is_a_hold():
    report = dict(spatialReadings={}, spatialChecks={})
    row = dict(id='a', name='Test', exerciseType='BODY_WEIGHT', planningProfile=dict(inferred={}))
    publication.screen([row], [], {}, report)
    assert report['publicationDecisions']['a'] == 'REVIEW'


def test_equipment_prefix_shares_one_title_reading(monkeypatch):
    seen = []

    def respond(client, messages, **kwargs):
        seen.append(json.loads(messages[-1]['content']))
        return json.dumps(dict(grip='neutral', placement='unspecified')), None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', respond)
    rows = [dict(id='a', name='Vertical Lift'), dict(id='b', name='Handle Vertical Lift',
                                                    requiredAccessoryEquipmentIds=['gear'])]
    items = {'gear': dict(name='Handles', type='CUSTOM', capabilities=[])}
    report = dict(physicalIdentities={k: dict(position='hanging', grip='neutral') for k in ('a', 'b')})
    records = identity.requirements(rows, items, report, None, 1, None)
    assert seen == [{'name': 'Vertical Lift'}]
    assert records['a'] == records['b']


def test_retry_only_invalid_structured_readings(monkeypatch):
    seen = []

    def respond(client, messages, **kwargs):
        seen.append(json.loads(messages[-1]['content'])['name'])
        if seen == ['a']:
            error = ValueError('invalid')
            error.diagnostics = {}
            raise error
        return '{"grip":"neutral","placement":"unspecified"}', None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', respond)
    rows = [dict(id=k, name=k) for k in ('a', 'b')]
    assert len(identity.collect(rows, None, 1, title_only=True, schema=identity._RELATIONS)) == 2
    assert seen == ['a', 'a', 'b']


def test_named_inverse_is_distinct_from_return_or_sequence():
    from exercise_library_generator_pkg.plan_evidence import name_conflicts
    plan = dict(motion='extend', mode='effort', gripHands=1, pattern='isolation', position='standing',
                extension={}, joint='elbow', contact='grip')
    text = dict(name='Elbow Flexion', setupCue='Stand.', executionCue='Straighten and return.')
    assert name_conflicts(plan, text, None)
    assert not name_conflicts(plan, dict(text, name='Elbow Extension'), None)
    assert not name_conflicts(dict(plan, extension=dict(kind='sequence')), text, None)


def test_allowed_alternative_does_not_authorize_its_opposite():
    rule = dict(neutral='permitted', pronated='forbidden', supinated='permitted', mixed='unknown')
    assert not identity._gap('grip', rule, 'neutral')
    assert identity._gap('grip', rule, 'pronated')
    assert not identity._gap('grip', rule, 'mixed')
    assert 'Missing' in identity._gap('grip', dict(neutral='mandatory'), None)
    assert 'Inconsistent' in identity._gap('grip', dict(neutral='mandatory', mixed='mandatory'), 'neutral')


def test_partial_schema_repair_keeps_confirmed_values(monkeypatch):
    from workout_generator_pkg.api_client import StructuredResponseError
    from jsonschema import ValidationError
    calls = []

    def respond(client, messages, *, output_schema, **kwargs):
        calls.append(set(output_schema['properties']))
        if len(calls) == 1:
            error = StructuredResponseError('{"grip":"neutral","placement":"invalid"}', ValidationError('invalid'))
            error.diagnostics = {}
            raise error
        return '{"placement":"behind_legs"}', None, None

    monkeypatch.setattr('workout_generator_pkg.api_client.call_model', respond)
    rows = [dict(id='x', planningProfile=dict(inferred=dict(setupCue='Start', executionCue='Move')))]
    result = identity.collect(rows, None, 1, schema=identity._RELATIONS)
    assert result['x'] == dict(grip='neutral', placement='behind_legs')
    assert calls == [{'grip','placement'}, {'placement'}]


def test_field_proof_cannot_clear_another_disagreement():
    from test_movement_identity import reading
    from test_publication_gate import movement
    row = movement('x')
    proof = dict(verdict='compatible', left='laterality: bilateral')
    facts = identity.project(reading(laterality='unilateral', fixed=['hip']))
    report = dict(physicalIdentities={'x': facts}, movementPlans={'x': dict(movement=dict(pattern='hinge'))},
                  metadataChecks={'x': {'laterality': proof}})
    held = publication.screen([row], [], {}, report)
    assert held == {'x': ['Hip hinge declared with fixed hips']}


def test_confirmed_braces_exclude_direct_assistant_and_sourced_roles():
    profile = dict(review='independent_pass', inferred={}, derived=dict(muscles=dict(
        primary=['chest'], secondary=['triceps'])), sourced=dict(reviewedExecution=dict(supportingMuscles=['abs'])))
    evidence = dict(confirmedBraces=['chest', 'triceps', 'abs', 'obliques', 'unknown'])
    identity.bind_stabilizers([dict(id='x', planningProfile=profile)], {'x': evidence})
    assert profile['inferred']['stabilizers'] == ['obliques']
    assert 'stabilizers' not in profile['unresolved']


@pytest.mark.parametrize('motion,anchor,travel,start', [
    ('adduct', 'back', 'forward', 'open to the side'),
    ('abduct', 'forward', 'back', 'reaching forward')])
def test_horizontal_shoulder_action_defines_start(motion, anchor, travel, start):
    from exercise_library_generator_pkg.plan_cues import compile_cues
    plan = dict(target='chest', plane='transverse', position='standing', pattern='isolation',
                laterality='unilateral', joint='shoulder', motion=motion, axis='vertical',
                mode='effort', anchor=anchor, lever='offset', torso='braced', demand='MODERATE',
                supports={}, supportHands=0, percentage=None, contact='handle', gripHands=1, travel=travel)
    cues = compile_cues(plan, dict(type='PLATELOADEDCABLE'), {})
    assert 'arm ' + start + ' at chest height' in cues['setupCue']


def test_cable_travel_names_the_moving_contact():
    from exercise_library_generator_pkg.plan_cues import compile_cues
    plan = dict(target='back', plane='sagittal', position='standing', pattern='straight_arm_pull',
                laterality='unilateral', joint='shoulder', motion='extend', axis='horizontal',
                mode='effort', anchor='up', lever='offset', torso='braced', demand='MODERATE',
                supports={}, supportHands=0, percentage=None, contact='handle', gripHands=1, travel='down')
    cues = compile_cues(plan, dict(type='PLATELOADEDCABLE'), {})
    assert 'moving the handle down' in cues['executionCue']
