from exercise_library_generator_pkg.movement_trace import conflicts
from exercise_library_generator_pkg.support_checks import questions


def test_rear_brace_cannot_clear_standing_or_unresolved_surface():
    items = {'seat': {'capabilities': ['FLAT_BENCH']}}

    def check(action):
        facts = dict(setupCue='Trailing foot on bench.', executionCue=action)
        return questions(dict(name='Movement', requiredAccessoryEquipmentIds=['seat'],
                              planningProfile=dict(inferred=facts)), items)

    assert not check('Front foot flat, bend the knee.')
    assert not check('Lead foot flat on the floor.')
    assert check('Lead foot flat on a second bench.')
    assert check('Front foot flat, then step up onto the bench.')
    assert check('Shift weight.')


def test_trace_respects_explicit_free_support_option_only_for_its_contact():
    def check(setup, action='Move.', **facts):
        facts.update(setupCue=setup, executionCue=action)
        row = dict(name='Movement', planningProfile=dict(inferred=facts))
        trace = dict(position='seated', contacts=['bench', 'rack'], phases=[])
        return list(conflicts(row, {}, trace))

    rack = check('Rest on your thigh or bench.')
    assert len(rack) == 1 and 'RACK' in rack[0]
    assert check('Rest on a bench or on the floor.') == rack
    assert len(check('Rest on a bench.')) == 2
    assert len(check('Rest on a box or bench.')) == 2
    assert len(check('Rest on thigh or bench.', 'Then sit on the bench.')) == 2
    assert len(check('Rest on thigh or bench.', support='bench')) == 2
