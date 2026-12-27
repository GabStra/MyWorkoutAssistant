"""Linked efforts keep their own independently assessed direct muscle roles."""
import json

import pytest

from exercise_library_generator_pkg.generator import review_library_muscle_semantics
from exercise_library_generator_pkg.inventory_cache import InventoryCache


def inputs():
    row = dict(id='r', name='Linked movement', exerciseType='WEIGHT', equipmentId='load',
               requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None,
               muscleGroups=['FRONT_DELTOIDS'], secondaryMuscleGroups=['FRONT_BICEPS'],
               exerciseCategory='MODERATE_COMPOUND')
    library = dict(exerciseDefinitions=[row], accessoryEquipments=[],
                   equipments=[dict(id='load', type='DUMBBELL', name='Load')])
    first = dict(pattern='isolation', joint='elbow', motion='flex', plane='sagittal',
                 travel='up', laterality='unilateral', target='biceps')
    second = dict(first, pattern='vertical_press', joint='multiple', motion='compound', target='shoulders')
    return library, {'r': dict(plan=dict(first, extension=dict(kind='sequence', following=second)))}


def test_ordered_efforts_override_neither_review_nor_cache(tmp_path):
    library, plans = inputs()
    cache = InventoryCache(tmp_path, 'offline')
    calls = []

    def reviewer(_client, messages, *args, **kwargs):
        rows = json.loads(messages[1]['content'])['definitions']
        calls.append(rows)
        if 'loadedStage' not in rows[0]:
            return json.dumps(dict(reviews=[dict(reference=rows[0]['reference'],
                                                muscleGroups=['FRONT_DELTOIDS'],
                                                secondaryMuscleGroups=['FRONT_BICEPS'])]))
        assert [r['loadedStage']['joint'] for r in rows] == ['elbow', 'multiple']
        assert all('target' not in r['loadedStage'] and 'currentMuscleGroups' not in r for r in rows)
        return json.dumps(dict(reviews=[
            dict(reference=rows[1]['reference'], muscleGroups=['FRONT_DELTOIDS'],
                 secondaryMuscleGroups=['BACK_TRICEPS']),
            dict(reference=rows[0]['reference'], muscleGroups=['FRONT_BICEPS'],
                 secondaryMuscleGroups=['FRONT_DELTOIDS']),
        ]))

    def review(context):
        return review_library_muscle_semantics(
            None, library, review_call=reviewer, review_cache=cache, physical_plans=context
        )['exerciseDefinitions'][0]

    original = library['exerciseDefinitions'][0]
    assert review(None) == original
    expected = dict(original, muscleGroups=['FRONT_BICEPS', 'FRONT_DELTOIDS'],
                    secondaryMuscleGroups=['BACK_TRICEPS'])
    assert review(plans) == expected
    assert review(plans) == expected
    assert len(calls) == 2
    plans['r']['plan']['extension']['following']['plane'] = 'frontal'
    assert review(plans) == expected
    assert len(calls) == 3
    assert '_loadedStages' not in original


def test_reversed_stage_attribution_cannot_pass_on_the_combined_set():
    library, plans = inputs()

    def swapped(_client, messages, *args, **kwargs):
        rows = json.loads(messages[1]['content'])['definitions']
        return json.dumps(dict(reviews=[
            dict(reference=row['reference'], muscleGroups=[primary], secondaryMuscleGroups=[])
            for row, primary in zip(rows, ['FRONT_DELTOIDS', 'FRONT_BICEPS'], strict=True)
        ]))

    with pytest.raises(ValueError, match='STAGE_1 direct regions conflict'):
        review_library_muscle_semantics(None, library, review_call=swapped, physical_plans=plans)


def test_missing_direct_target_in_either_stage_is_a_hold():
    from exercise_library_generator_pkg.structured_discovery import missing_evidence
    _, plans = inputs()
    entry = dict(plans['r'], cues=dict(setupCue='a', executionCue='b', jointAction='c'))
    def check(primary):
        profile = dict(inferred=entry['cues'], derived=dict(muscles=dict(primary=primary)))
        return missing_evidence(dict(planningProfile=profile), entry)
    assert check(['biceps']) == ['following primary target']
    assert check(['shoulders']) == ['primary target']
    assert check(['biceps', 'shoulders']) == []
