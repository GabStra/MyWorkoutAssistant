"""Paired physical changes, independent of exercise names and labels."""
import pytest

from exercise_library_generator_pkg import spatial
from exercise_library_generator_pkg.mechanics import equipment_facts


def gear(kind=None, *supports):
    items = {0: dict(type=kind)}
    items.update({i: dict(capabilities=[cap]) for i, cap in enumerate(supports, 1)})
    return equipment_facts(dict(equipmentId=0 if kind else None,
                                requiredAccessoryEquipmentIds=list(items)[1:]), items)


def facts(*events, **changes):
    reading = {key: 'unknown' for key in spatial.SCHEMA['properties']}
    reading['events'] = [dict(stage='work', contacts=event.split()) for event in events]
    return dict(reading, **changes)


@pytest.mark.parametrize('load,a,b', [
    (gear(None, 'GYMNASTIC_RINGS'), 'hands_suspended', 'feet_suspended'),
    (gear(None, 'BENCH'), 'back_upright', 'flat_surface'),
    (gear('BARBELL'), 'elbow_cradle', 'hands_on_same_load'),
    (gear('BARBELL'), 'feet_elevated', 'unracking'),
    (gear(), 'both_hands_gripping', 'fitting'),
])
def test_contacts_must_coexist_in_one_event(load, a, b):
    assert not spatial.concerns(facts(a, b), load)
    assert spatial.concerns(facts(a + ' ' + b), load)


def test_capacity_and_coupling():
    suspension = facts('hands_suspended feet_suspended')
    assert not spatial.concerns(suspension, gear(None, 'GYMNASTIC_RINGS', 'GYMNASTIC_RINGS'))
    assert spatial.concerns(facts('legs_secured'), gear(None, 'BENCH'))
    assert not spatial.concerns(facts('legs_secured'), gear(None, 'BENCH', 'ANKLE_RESTRAINT'))
    assert spatial.concerns(facts(spacing='narrows'), gear('BARBELL'))
    assert not spatial.concerns(facts(spacing='narrows'), gear('DUMBBELLS'))


def test_force_relative_to_stroke_and_axis():
    f = facts(joint='shoulder', mode='effort', travel='forward', lever='down')
    cable = gear('PLATELOADEDCABLE')
    assert not spatial.resistance(f, cable)
    assert spatial.resistance(dict(f, pull='forward'), cable)
    assert not spatial.resistance(dict(f, pull='back'), cable)
    assert not spatial.resistance(dict(f, pull='forward', mode='eccentric'), cable)
    free = gear('DUMBBELL')
    assert not spatial.resistance(f, free)  # instantaneous dead point
    assert spatial.resistance(dict(f, axis='vertical'), free)
    assert spatial.resistance(dict(f, plane='horizontal'), free)
    assert not spatial.resistance(dict(f, axis='vertical'), gear('WEIGHTVEST'))


def test_hypothesis_alone_does_not_hold_a_row():
    row = dict(id='x')
    report = dict(spatialReadings={'x':facts('legs_secured')}, spatialChecks={})
    assert list(spatial.disputed([row], {}, report)) == [row]
    assert not spatial.review(row, {}, report)
    report['spatialChecks']['x'] = facts('legs_secured')
    assert spatial.review(row, {}, report)


def test_anatomical_sweep_needs_upright_frame_and_one_working_joint():
    f = facts(joint='scapula', mode='effort', travel='up')
    load = gear('DUMBBELL')
    identity = dict(position='standing', actions=[['scapula', 'retraction']])
    assert spatial.resistance(f, load, identity)
    assert not spatial.resistance(f, load, dict(identity, position='prone'))
    identity['actions'].append(['shoulder', 'extension'])
    assert not spatial.resistance(f, load, identity)


def test_source_selection_and_exclusive_contacts(monkeypatch):
    from workout_generator_pkg import api_client
    from jsonschema import validate, ValidationError
    import json
    cues = dict(setupCue='Stand upright.', executionCue='Pull in, pause. Return slowly.')
    row = dict(id='sample', planningProfile=dict(inferred=cues))

    def strict(client, messages, *, output_schema, **kwargs):
        options = output_schema['properties']['stroke']['enum']
        assert options == ['Pull in', 'pause', 'Return slowly']
        event = dict(stage='work', grip='both_hands_gripping', hands='hands_suspended', feet='floor', back='none',
                     surface='none', load='none', task='none')
        result = facts(stroke=options[0], mode='effort')
        result['events'] = [event]
        validate(result, output_schema)
        with pytest.raises(ValidationError):
            validate(dict(result, stroke='Invented action'), output_schema)
        with pytest.raises(ValidationError):
            validate(dict(result, events=[dict(event, feet='hands_suspended')]), output_schema)
        return json.dumps(result), None, None

    monkeypatch.setattr(api_client, 'call_model', strict)
    reading = spatial.read([row], None, 1)['sample']
    assert reading['stroke'] == 'Pull in'
    assert not spatial.concerns(reading, gear(None, 'GYMNASTIC_RINGS'))
    assert 'enum' not in spatial.SCHEMA['properties']['stroke']


def test_grip_and_support_are_independent():
    event = dict(stage='work', grip='single', hands='external_hand_brace',
                 feet='floor', back='none', surface='none', load='other', task='none')
    f = facts()
    f['events'] = [spatial._event(event)]
    assert spatial.concerns(f, gear('DUMBBELL'))
    assert not spatial.concerns(f, gear('DUMBBELL', 'BENCH'))
    assert event['grip'] == 'single'
    f['events'] = [spatial._event(dict(event, grip='both_hands_gripping',
                                       hands='hands_suspended', feet='feet_suspended'))]
    assert spatial.concerns(f, gear(None, 'GYMNASTIC_RINGS'))


def test_repeated_but_incoherent_geometry_is_not_confirmation():
    row = dict(id='x', equipmentId='load')
    items = {'load': dict(type='DUMBBELL')}
    reading = facts(joint='shoulder', mode='effort', axis='vertical', travel='up')
    report = dict(spatialReadings={'x': reading}, spatialChecks={'x': reading})
    assert not spatial.review(row, items, report)
    assert reading['axis'] == 'vertical'
    reading.update(travel='left', plane='horizontal')
    assert spatial.review(row, items, report)
