import json

import pytest

from exercise_library_generator_pkg import generator, targeted


@pytest.mark.parametrize('requirements, error', [
    (['HIGH_PULLEY', 'ROPE_ATTACHMENT'], None),
    (['LOW_PULLEY', 'ROPE_ATTACHMENT'], 'unavailable capabilities'),
    (['ROPE_ATTACHMENT'], 'pulley-position'),
    (['HIGH_PULLEY'], 'attachment capability'),
    (['HIGH_PULLEY', 'WIDE_BAR_ATTACHMENT'], 'unavailable capabilities'),
])
def test_targeted_cable_requirements_use_only_linked_gear(monkeypatch, requirements, error):
    gear = {
        'equipments': [
            dict(id='first', type='PLATELOADEDCABLE', name='Cable',
                 capabilities=['ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'ROPE_ATTACHMENT']),
            dict(id='second', type='PLATELOADEDCABLE', name='Station',
                 capabilities=['HIGH_PULLEY', 'WIDE_BAR_ATTACHMENT']),
        ],
        'accessoryEquipments': [],
    }

    def classify(client, messages, *args, **kwargs):
        available = json.loads(messages[-1]['content'])['capabilitiesByReference']
        assert available['PRIMARY_CABLE_1'] == [
            'ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'ROPE_ATTACHMENT',
        ]
        return json.dumps({'M0': dict(exerciseType='WEIGHT', primary='PRIMARY_CABLE_1',
                                      accessories=[], requiredCapabilities=requirements,
                                      exerciseCategory='ISOLATION')})

    def validate(client, equipment, *, requested_candidates, **kwargs):
        candidate, = requested_candidates
        return {'exerciseDefinitions': [generator._validate_candidate(candidate, equipment)]}

    monkeypatch.setattr(generator, 'json_call_chat_max_with_loading', classify)
    monkeypatch.setattr(generator, 'generate_exercise_library', validate)
    requests = [{'name': 'Cable Rope Pushdown', 'timed': False}]
    if error:
        with pytest.raises(generator.InventoryCandidateError, match=error):
            targeted.generate_missing_definitions(None, gear, requests)
    else:
        definition, = targeted.generate_missing_definitions(None, gear, requests)
        assert definition['requiredCapabilities'] == requirements
        assert definition['equipmentId'] == 'first'
