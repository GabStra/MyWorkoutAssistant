import copy
import json

import pytest

from exercise_library_generator_pkg.planning_profiles import enrich_library
from workout_generator_pkg.exercise_library_tools import get_exercise_candidates
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload


def catalog():
    return dict(exerciseDefinitions=[dict(id='first', name='Static Hold', exerciseType='COUNTDOWN',
        muscleGroups=['FRONT_ABS'], secondaryMuscleGroups=[], requiredAccessoryEquipmentIds=[])],
        equipments=[], accessoryEquipments=[], exerciseMovements=[{'movementRef': 'old'}])


def test_review_does_not_create_authoritative_facts_or_prescriptions(tmp_path):
    source = catalog()
    original = copy.deepcopy(source)

    def propose(_, messages, *args, **kwargs):
        assert 'first' not in messages[-1]['content']
        return json.dumps({'M0': {'patterns': ['isometric'], 'stabilizers': ['abs'],
            'executionCue': 'Hold for 30 seconds', 'demands': ['axial_loading'],
            'family': 'hold', 'bench': 'incline', 'setupCue': 'Set your stance.'}})

    def review(_, messages, *args, **kwargs):
        proposal = json.loads(messages[-1]['content'])['proposals']['M0']
        assert 'executionCue' not in proposal
        return json.dumps({'M0': sorted(set(proposal) - {'family'})})

    result = enrich_library(source, calls=(propose, review))
    assert source == original
    path = tmp_path / 'library.json'
    path.write_text(json.dumps(result))
    payload = _load_exercise_library_payload(path)
    item = get_exercise_candidates({'definition_ids': ['LIBRARY_0']}, payload)['exercises'][0]
    assert item['planningProfile']['inferredOnly'] == {
        'patterns': ['isometric'], 'demands': ['axial_loading'], 'setupCue': 'Set your stance.'}
    assert item['planningProfile']['anatomicalParticipation']['primary'] == ['abs']
    assert item['creditsPerWorkingSet'] == {}
    assert item['programmingDemandFacts']['axial_loading']['status'] == 'unknown'
    assert 'reviewedExerciseFamily' not in item
    assert payload['exerciseMovements'] == source['exerciseMovements']
    assert enrich_library(result, calls=(None, None)) == result
    result['exerciseDefinitions'][0]['name'] = 'Changed'
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match='Stale'):
        _load_exercise_library_payload(path)
    assert enrich_library(result)['exerciseDefinitions'][0]['planningProfile']['inferred'] == {}


def test_missing_review_cannot_publish_and_existing_duplicate_is_not_merged():
    source = catalog()
    source['exerciseDefinitions'].append(dict(source['exerciseDefinitions'][0], id='second'))
    result = enrich_library(source)
    assert result['planningReview']['conflicts'][0]['definitionIds'] == ['first', 'second']
    assert len(result['exerciseDefinitions']) == 2
    with pytest.raises(ValueError, match='Duplicate exercise configuration'):
        enrich_library(source, generated=True)
    with pytest.raises(ValueError, match='slots'):
        enrich_library(catalog(), calls=(lambda *a, **k: '{"M0":{}}', lambda *a, **k: '{}'))


def test_interrupted_batch_resumes_only_unchanged_reviewed_identity():
    source = catalog()
    source['exerciseDefinitions'].append(dict(source['exerciseDefinitions'][0], id='b', name='Other Hold'))
    seen, checkpoints = [], []

    def classify(_, messages, *args, **kwargs):
        seen.append(json.loads(messages[-1]['content'])['movements']['M0']['name'])
        return json.dumps({'M0': {'patterns': ['isometric'], 'focus': ['calves']}})

    def review(*args, **kwargs):
        if len(seen) == 2:
            raise RuntimeError('interrupted')
        return json.dumps({'M0': ['patterns', 'focus']})

    with pytest.raises(RuntimeError, match='interrupted'):
        enrich_library(source, calls=(classify, review), batch_size=1, progress=checkpoints.append)
    result = enrich_library(checkpoints[-1], calls=(classify, review), batch_size=1)
    assert seen == ['Static Hold', 'Other Hold', 'Other Hold']
    for definition in result['exerciseDefinitions']:
        assert definition['planningProfile']['inferred'] == {'patterns': ['isometric']}
