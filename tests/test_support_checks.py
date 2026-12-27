from exercise_library_generator_pkg.support_checks import questions


def test_standing_rating_must_belong_to_linked_bench():
    row = dict(name='Loaded step-down', requiredAccessoryEquipmentIds=['seat', 'rack'])
    items = {'seat': dict(capabilities=['FLAT_BENCH']),
             'rack': dict(capabilities=['STANDING_RATED_PLATFORM'])}
    assert questions(row, items)
    assert not questions(dict(row, name='Rear foot elevated split stance'), items)
    items['seat']['capabilities'].append('STANDING_RATED_PLATFORM')
    assert not questions(row, items)


def test_pins_are_distinct_from_ordinary_rack_hooks():
    row = dict(name='Dead start from pins', equipmentId='bar', requiredAccessoryEquipmentIds=['rack'])
    items = {'bar': dict(type='BARBELL'), 'rack': dict(capabilities=['RACKED_BAR_SUPPORT'])}
    assert questions(row, items)
    items['rack']['capabilities'].append('ADJUSTABLE_SAFETY_PINS')
    assert not questions(row, items)


def test_prone_bench_support_and_hand_support_differ():
    row = dict(name='Alternating pull', equipmentId='pair')
    items = {'pair': dict(type='DUMBBELLS')}
    motion = dict(position='prone', contacts=['hands', 'feet'], attachment='hands')
    assert questions(row, items, motion)
    assert not questions(row, items, dict(motion, contacts=['hands', 'feet', 'chest']))
    items['pair']['capabilities'] = ['NONROLLING_HANDLES']
    assert not questions(row, items, motion)


def test_retention_is_specific_to_load_and_contact():
    for kind, cue, rating in [('WEIGHTVEST', 'Rotate through inversion', 'INVERSION_RETENTION'),
                              ('DUMBBELL', 'Secure load on forefoot', 'FOOT_LOAD_RETENTION'),
                              ('CARDIO_MACHINE', 'Pedal with one leg', 'PEDAL_RETENTION')]:
        row = dict(name='Control', equipmentId='load', planningProfile={'inferred': {'setupCue': cue}})
        assert questions(row, {'load': dict(type=kind)})
        assert not questions(row, {'load': dict(type=kind, capabilities=[rating])})


def test_fixed_foot_contact_is_not_evidence_of_a_moving_foot_load():
    row = dict(name='Kneeling lever', equipmentId='load')
    motion = dict(attachment='feet', moving='torso')
    assert not questions(row, {'load': dict(type='DUMBBELL')}, motion)


def test_direction_and_grip_must_be_verified_on_the_roller():
    row = dict(name='Single-arm circles', requiredAccessoryEquipmentIds=['roller'])
    items = {'roller': dict(capabilities=['CORE_ROLLER'])}
    assert len(questions(row, items)) == 2
    items['roller']['capabilities'].extend(['SINGLE_HAND_ROLLER', 'MULTIDIRECTIONAL_ROLLER'])
    assert not questions(row, items)


def test_verify_pelvic_load_without_flagging_upright_motion():
    row = dict(name='Hip extension', equipmentId='load')
    motion = dict(position='supine', moving='pelvis', attachment='hips')
    for kind in ('WEIGHTVEST', 'PLATELOADEDCABLE'):
        items = {'load': dict(type=kind)}
        assert questions(row, items, motion)
        assert not questions(row, items, dict(motion, position='standing'))


def test_bench_bracing_requires_positive_evidence_and_steps_take_precedence():
    items = {'seat': dict(capabilities=['FLAT_BENCH'])}

    def check(setup, action='', profile=None):
        row = dict(name='Movement', requiredAccessoryEquipmentIds=['seat'],
                   planningProfile=dict(inferred=dict(setupCue=setup, executionCue=action)))
        return questions(row, items, profile)

    assert check('Place one foot on the bench.')
    assert check('Rear foot on bench.')
    assert not check('Rear foot on bench.', 'Drive through your front foot.')
    assert not check('Feet on bench with hands on floor.')
    assert not check('Feet on bench.', profile=dict(position='prone', contacts=['hands', 'feet']))
    assert check('Feet on bench with hands on floor.', 'Step up onto it.')
    assert check('Stand tall on the bench.')


def test_inverted_label_needs_orientation_evidence():
    items = {'vest': dict(type='WEIGHTVEST')}

    def check(cue, position='unknown'):
        row = dict(name='Inverted pull', equipmentId='vest', planningProfile=dict(inferred=dict(setupCue=cue)))
        return questions(row, items, dict(position=position))

    assert check('')
    assert not check('Heels on the floor, brace the torso.')
    assert not check('Hang beneath the support and pull the sternum toward it.', 'suspended')
    assert check('Feet on floor, then rotate upside down.')
    assert check('Heels on floor.', 'inverted')
