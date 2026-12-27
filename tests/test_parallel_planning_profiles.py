import json
from copy import deepcopy
from threading import Barrier, Event, get_ident

import pytest

from exercise_library_generator_pkg.planning_profiles import enrich_library


def library():
    return dict(exerciseDefinitions=[
        dict(id=name.lower(), name=name, exerciseType='COUNTDOWN', muscleGroups=['FRONT_ABS'],
             secondaryMuscleGroups=[], requiredAccessoryEquipmentIds=[name.lower()])
        for name in ('Plank', 'Hold')
    ], accessoryEquipments=[dict(id=name.lower(), name=name) for name in ('Plank', 'Hold')])


def proposal(_, messages, *args, **kwargs):
    rows = json.loads(messages[-1]['content'])['movements']
    return json.dumps({key: dict(family=row['name']) for key, row in rows.items()})


def approve(_, messages, *args, **kwargs):
    rows = json.loads(messages[-1]['content'])['proposals']
    return json.dumps({key: ['family'] for key in rows})


def families(payload):
    return [row['planningProfile']['inferred'].get('family') for row in payload['exerciseDefinitions']]


def test_out_of_order_batches_publish_serial_snapshots_in_library_order():
    main_thread = get_ident()
    ready = Barrier(2, timeout=5)
    checkpointed = Event()
    snapshots = []

    def delayed(client, messages, *args, **kwargs):
        ready.wait()
        if 'Plank' in messages[-1]['content']:
            assert checkpointed.wait(5)
        return proposal(client, messages)

    def save(snapshot):
        assert get_ident() == main_thread
        snapshots.append(snapshot)
        checkpointed.set()

    result = enrich_library(library(), calls=(delayed, approve), max_workers=2, batch_size=1, progress=save)
    assert [families(s) for s in snapshots] == [[None, 'Hold'], ['Plank', 'Hold']]
    assert result == enrich_library(library(), calls=(proposal, approve))


def test_partial_failure_keeps_successes_and_resume_only_queries_missing_rows():
    ready = Barrier(2, timeout=5)
    snapshots = []

    def fail_one(client, messages, *args, **kwargs):
        ready.wait()
        if 'Plank' in messages[-1]['content']:
            raise RuntimeError('interrupted')
        return approve(client, messages)

    with pytest.raises(RuntimeError, match='interrupted'):
        enrich_library(library(), calls=(proposal, fail_one), batch_size=1,
                       max_workers=2, progress=snapshots.append)
    assert [families(s) for s in snapshots] == [[None, 'Hold']]
    seen = []

    def record(client, messages, *args, **kwargs):
        seen.extend(row['name'] for row in json.loads(messages[-1]['content'])['movements'].values())
        return proposal(client, messages)

    source = library()
    source['exerciseDefinitions'].reverse()
    result = enrich_library(source, calls=(record, approve), max_workers=2, resume_from=snapshots[-1])
    assert families(result) == ['Hold', 'Plank']
    assert seen == ['Plank']
    assert families(snapshots[-1]) == [None, 'Hold']


def test_reuse_invalidates_only_definitions_linked_to_changed_equipment():
    source = library()
    saved = enrich_library(source, calls=(proposal, approve))
    original = deepcopy(saved)
    source['accessoryEquipments'][0]['capabilities'] = ['FLAT_BENCH']
    refreshed = enrich_library(source, resume_from=saved)
    assert families(refreshed) == [None, 'Hold']
    assert saved == original
    saved['exerciseDefinitions'].append(saved['exerciseDefinitions'][0])
    with pytest.raises(ValueError, match='duplicate exercise identity'):
        enrich_library(source, resume_from=saved)


def test_invalid_worker_count_rejected():
    with pytest.raises(ValueError, match='worker count'):
        enrich_library(library(), max_workers=0)


def test_duplicate_nested_response_is_retried_without_repeating_proposal():
    calls = []

    def duplicate_once(client, messages, *args, **kwargs):
        calls.append(messages[0]['content'])
        if len(calls) == 1:
            return '{"M0":["family"],"M0":[],"M1":[]}'
        return approve(client, messages)

    assert families(enrich_library(library(), calls=(proposal, duplicate_once))) == ['Plank', 'Hold']
    assert len(calls) == 2 and 'Duplicate planning response key' in calls[1]
    with pytest.raises(ValueError, match='Duplicate planning response key'):
        enrich_library(library(), calls=(lambda *a, **k: '{"M0":{"family":"A","family":"B"},"M1":{}}', approve))


def test_unoffered_review_field_retries_only_the_decision():
    steps = []

    def classify(*args, **kwargs):
        steps.append('propose')
        return proposal(*args, **kwargs)

    def decide(*args, **kwargs):
        steps.append('decide')
        if len(steps) == 2:
            return '{"M0":["family","bench"],"M1":["family"]}'
        return approve(*args, **kwargs)

    assert families(enrich_library(library(), calls=(classify, decide))) == ['Plank', 'Hold']
    assert steps == ['propose', 'decide', 'decide']
    with pytest.raises(ValueError, match='select each field'):
        enrich_library(library(), calls=(classify, lambda *args, **kwargs: '{"M0":["bench"],"M1":[]}'))


def test_isolated_planning_ignores_grouped_checkpoint_and_keeps_stable_slots():
    grouped = enrich_library(library(), calls=(proposal, approve))
    seen = []

    def record(client, messages, *args, **kwargs):
        data = json.loads(messages[-1]['content'])
        assert list(data['movements']) == ['M0']
        seen.append(messages)
        return (approve if 'proposals' in data else proposal)(client, messages)

    rows = library()
    expected = enrich_library(rows, calls=(record, record), isolated_reviews=True, resume_from=grouped)
    assert len(seen) == 4
    first = seen.copy()
    seen.clear()
    rows['exerciseDefinitions'].reverse()
    reversed_result = enrich_library(rows, calls=(record, record), isolated_reviews=True, batch_size=1)
    assert seen == first[2:] + first[:2]
    assert families(expected) == families(reversed_result)[::-1]
