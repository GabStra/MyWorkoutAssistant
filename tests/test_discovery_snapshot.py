"""A planning retry must consume exactly the previously selected inventory."""
import json

import pytest

from exercise_library_generator_pkg import generator as g, structured_discovery
from test_catalogue_discovery import generate
from test_incremental_library import library, row


def test_resume_preserves_selection_and_plan_without_rediscovery(monkeypatch):
    base = library(row())
    reports = []
    gear = {key: base[key] for key in ('equipments', 'accessoryEquipments')}

    def scope(equipment, allowed, request, description, existing, invoke, receipt, **kwargs):
        if allowed != {'db'}:
            return []
        candidate = g._validate_candidate(dict(
            name='Dumbbell Hammer Curl', exerciseType='WEIGHT', equipmentId='db',
            requiredAccessoryEquipmentIds=[], bodyWeightPercentage=None), equipment)
        receipt['renderedPlans'] = [dict(candidate=candidate, plan={'target': 'arm'},
                                         cues={'setupCue': 'Stand upright.'})]
        return [candidate]

    def unexpected(*args, **kwargs):
        pytest.fail('A resume cannot resample the inventory')

    monkeypatch.setattr(structured_discovery, 'discover_scope', scope)
    options = dict(audit_passes=0, structured_discovery=True, normalized_novelty=False,
                   use_catalogue=False, review_checkpoint_callback=reports.append)
    original = generate(gear, unexpected, base_library=base, **options)
    saved = json.loads(json.dumps(reports[-1]))
    monkeypatch.setattr(structured_discovery, 'discover_scope', unexpected)
    report = {}
    resumed = generate(gear, unexpected, base_library=base, resume_planning_from=saved,
                       coverage_report=report, **options)
    assert report['resumedDiscovery'] and report['selected'] == ['Dumbbell Hammer Curl']
    assert resumed == original
    assert reports[-1]['physicalPlans'] == saved['physicalPlans']
    assert reports[-1]['physicalPlans']

    for changed, prior in [(dict(gear, accessoryEquipments=[]), base), (gear, library(row('Other')))]:
        with pytest.raises(ValueError, match='Discovery checkpoint'):
            generate(changed, unexpected, base_library=prior, resume_planning_from=saved, **options)
    saved['discoverySnapshot']['selection'][0][1]['cues'].clear()
    with pytest.raises(ValueError, match='Discovery checkpoint'):
        generate(gear, unexpected, base_library=base, resume_planning_from=saved, **options)


def test_resume_preserves_quantity_labels_when_raw_catalogue_names_collide(monkeypatch):
    from test_catalogue_discovery import discover, gear

    equipment = dict(equipments=[gear('Dumbbell', 'DUMBBELL'), gear('Dumbbell Pair', 'DUMBBELLS')],
                     accessoryEquipments=[])
    seeds = [r for r in discover(equipment)[0] if r['name'] == 'Dumbbell Deadlift']
    assert len(seeds) == 2
    monkeypatch.setattr('exercise_library_generator_pkg.discovery.discover', lambda _: (seeds, []))
    monkeypatch.setattr(structured_discovery, 'discover_scope', lambda *args, **kwargs: [])
    snapshots = []
    options = dict(audit_passes=0, structured_discovery=True, review_checkpoint_callback=snapshots.append)
    original = generate(equipment, None, **options)
    assert len(original['exerciseDefinitions']) == 2
    saved = json.loads(json.dumps(snapshots[-1]))
    assert generate(equipment, None, resume_planning_from=saved, **options) == original
    # Resuming cannot mutate the checkpoint or accept modified offer counts.
    assert 'records' not in saved['discoverySnapshot']['movementRegistry']
    saved['discoverySnapshot']['movementRegistry']['offers']['unknown'] = 1
    with pytest.raises(ValueError, match='Discovery checkpoint'):
        generate(equipment, None, resume_planning_from=saved, **options)
