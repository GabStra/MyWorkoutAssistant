"""Plan-owned advisory metadata must survive review and cache reuse."""
import json

from exercise_library_generator_pkg.plan_metadata import programming_hints
from exercise_library_generator_pkg.planning_profiles import _reconcile, enrich_library
from test_library_planning_profiles import catalog


def record():
    return dict(plan=dict(pattern='isometric', joint='trunk', motion='hold', plane='sagittal',
                          target='abs', laterality='bilateral', position='kneeling', torso='braced',
                          contact='body', gripHands=0, supportHands=0, supports={}, anchor='none',
                          mode='brace', travel='stationary'),
                cues=dict(setupCue='Kneel upright.', executionCue='Hold your torso steady.',
                          jointAction='Resist trunk extension.'))


def test_rebuild_approved_projection_on_cache_hit_without_calls():
    physical = record()
    receipts = {}
    calls = []

    def review(_, messages, *args, **kwargs):
        calls.append(json.loads(messages[-1]['content'])['requiredCues'])
        return json.dumps(dict.fromkeys(physical['cues'], 'ok'))

    def enrich(library):
        return enrich_library(library, calls=(None, review), physical_plans={'first': physical},
                              review_receipts=receipts)

    result = enrich(catalog())
    profile = result['exerciseDefinitions'][0]['planningProfile']
    expected = dict(profile['inferred'])
    assert expected['progression'] == ['duration']
    assert expected['demands'] == ['unsupported_trunk']
    assert expected['family'] == 'trunk hold sagittal'
    for field in ('progression', 'demands', 'family'):
        profile['inferred'].pop(field)
    _reconcile(profile)
    assert enrich(result)['exerciseDefinitions'][0]['planningProfile']['inferred'] == expected
    assert len(calls) == 1


def test_supported_properties_require_matching_evidence():
    physical = record()
    profile = dict(derived=dict(type='COUNTDOWN', muscles=dict(primary=['abs'])),
                   sourced=dict(programmingDemands=dict(unsupported_trunk=dict(present=False, source='review'))),
                   inferred=dict(physical['cues']), review='independent_pass')
    profile['inferred'].pop('executionCue')
    _reconcile(profile, physical)
    assert 'progression' in profile['unresolved']
    profile['inferred'].update(physical['cues'], progression=['load', 'reps', 'leverage'])
    _reconcile(profile, physical)
    assert 'demands' not in profile['inferred']
    assert profile['inferred']['progression'] == ['duration', 'leverage']


def test_tracking_load_and_contact_are_independent():
    plan = dict(record()['plan'], pattern='isolation', joint='shoulder', motion='abduct',
                position='supine', torso='resting', supports={'S1': 'bench_flat'}, gripHands=1,
                contact='grip', mode='effort')
    facts = dict(type='WEIGHT', selectableLoad=dict(selectableCount=1))
    fixed = programming_hints(plan, facts)
    assert fixed['progression'] == ['reps']
    assert fixed['demands'] == ['grip']
    facts['selectableLoad']['selectableCount'] = 2
    adjusted = programming_hints(dict(plan, plane='frontal'), facts)
    assert adjusted['progression'] == ['reps', 'load']
    assert adjusted['family'] != fixed['family']
