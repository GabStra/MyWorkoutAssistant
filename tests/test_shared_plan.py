from copy import deepcopy

from exercise_library_generator_pkg import plan_metadata as plans, publication
from test_publication_gate import movement


def physical():
    return dict(plan=dict(joint='shoulder', motion='adduct', plane='transverse',
                          pattern='isolation', position='standing', laterality='unilateral',
                          mode='effort', travel='forward', axis='vertical', torso='braced',
                          lever='offset', contact='handle', anchor='back', gripHands=1,
                          supports={}, supportHands=0, target='chest', demand='MODERATE'))


def test_projecting_a_plan_is_pure_and_shared_with_saved_records():
    row = movement('test', equipmentId='x', exerciseType='WEIGHT')
    record = physical()
    original = deepcopy((row, record))
    projected = plans.movement_plan(row, solved=record)
    assert (row, record) == original
    report = {}
    plans.record_plans([row], {'test': record}, report)
    assert projected == report['movementPlans']['test']
    intent = dict(position='standing', bearing='none', laterality='unilateral',
                  pattern='isolation', contact='handle', target='chest',
                  actions=[['shoulder', 'horizontal_adduction']], prescription='repetitions')
    proposed = plans.movement_plan(row, intent=intent)
    assert plans.working_actions(projected['movement']) == plans.working_actions(proposed['movement'])
    assert plans.prescription(projected) == plans.prescription(proposed)
    assert plans.physical_key(projected) != plans.physical_key(proposed)
    assert plans.movement_plan(row) is None


def test_only_known_working_stages_are_projected_in_order():
    start = dict(pattern='lunge', joint='multiple', motion='compound')
    ankle = dict(joint='ankle', plane='sagittal', motion='extend')
    sequence = dict(start, extension=dict(kind='sequence', following=ankle))
    assert plans.working_actions(sequence) == (('hip','extension'), ('knee','extension'),
                                               ('ankle','plantarflexion'))
    assert not plans.working_actions(dict(start, pattern='other'))
    assert not plans.working_actions(dict(motion='cycle', joint='multiple', plane='sagittal'))
    assert not plans.working_actions(dict(start, extension={'kind':'sequence'}))


def test_identity_preserves_physical_and_prescription_variants():
    record = plans.movement_plan(movement('x'), solved=physical())
    key = plans.physical_key(record)
    assert key
    assert key == plans.physical_key(dict(record, movement=dict(record['movement'], demand='LOW')))
    for axis, changes in [('equipment', dict(gripHands=2)), ('equipment', dict(anchor='up')),
                          ('movement', dict(laterality='bilateral')), ('movement', dict(travel='up')),
                          ('prescription', dict(intent='hold')), ('prescription', dict(intent='progressive'))]:
        changed = dict(record, **{axis:dict(record[axis], **changes)})
        assert plans.physical_key(changed) != key
    assert plans.physical_key(dict(record, equipment=dict(contact='handle'))) is None


def test_matching_protocol_cannot_supply_missing_contact_evidence():
    old, new = movement('old'), movement('new', 'Other wording.')
    a = plans.movement_plan(old, solved=physical())
    b = plans.movement_plan(new, intent=dict(pattern='isolation',position='standing',laterality='unilateral',
                                             contact='handle',bearing='none',actions=[['shoulder','horizontal_adduction']],
                                             target='chest',prescription='repetitions'))
    evidence = dict(actions=b['movement']['actions'], position='standing', laterality='unilateral',
                    support='unsupported', pattern='isolation', contacts=[], strokes=[])
    vote = dict(verdict='same')
    report = dict(physicalIdentities={'old':evidence,'new':evidence},
                  retainedMovementPlans={'old':a},movementPlans={'new':b},
                  identityChecks=[dict(id='new',peer='old',first=vote,second=vote)])
    pending = {}
    assert not publication.decisions([new], [old], {}, report, pending=pending)
    assert pending == {'new':['Unresolved movement identity']}
