from exercise_library_generator_pkg.movement_cycle import check
from test_movement_trace import phase, trace


def plan(intent='repetitions', pattern='isolation'):
    return dict(movement=dict(pattern=pattern), equipment={}, prescription=dict(intent=intent))


def test_repetition_needs_observed_return():
    assert check(plan(), None)['missing']
    assert check(plan(), trace(phase()))['missing']
    result = check(plan(), trace(phase(), phase(action='lower', elbows='bent')))
    assert not any(result[k] for k in ('missing', 'conflicts', 'review'))
    first, last = result['transitions']
    assert first['end'] == last['start'] and last['end'] == first['start']


def test_ambiguous_endpoint_and_distinct_unclosed_effort():
    uncertain = check(plan(), trace(phase(), phase(action='lower')))
    assert uncertain['review'] and not uncertain['conflicts']
    separate = check(plan(), trace(phase(action='raise', elbows='bent', drivers=['deltoids']), phase()))
    assert separate['conflicts']


def test_hold_continuous_and_eccentric_do_not_require_return():
    assert not check(plan('hold'), trace(phase(action='hold')))['missing']
    assert check(plan('hold'), trace(phase(action='unknown')))['missing']
    assert check(plan('hold'), trace(phase()))['missing']
    assert not check(plan('continuous'), trace(phase(action='cycle')))['missing']
    assert not check(plan('eccentric'), trace(phase(action='lower')))['missing']


def test_repeated_direction_needs_observable_state_change_for_a_conflict():
    assert check(plan(), trace(phase(), phase()))['conflicts']
    ambiguous = check(plan(), trace(phase(), phase(), elbows='straight'))
    assert ambiguous['review'] and not ambiguous['conflicts']
    assert not check(plan(), trace(phase(action='rotate'), phase(action='rotate')))['conflicts']


def test_actor_motion_can_reverse_while_a_joint_stays_fixed():
    lift = phase(action='hold', path='rises')
    lower = phase(action='lower', path='descends')
    reading = trace(lift, lower, actor='body', elbows='straight')
    assert not check(plan(), reading)['missing']
    assert check(plan(), trace(lift, actor='body'))['missing']
    assert check(plan(), trace(lift, lift, actor='body'))['conflicts']
    assert not check(plan(), trace(lift, lift, lower, actor='body'))['conflicts']


def test_grip_tracks_objects_separately_from_hand_count():
    reading = trace(phase(owner='shared'), phase(action='lower', owner='shared', elbows='bent'), owner='shared')
    assert not check(plan(), reading, 'DUMBBELL')['conflicts']
    assert check(plan(), reading, 'DUMBBELLS')['conflicts']
    assert not check(plan(), reading, 'PLATELOADEDCABLE')['conflicts']
    reading['phases'][1]['owner'] = 'pair'
    assert check(plan(), reading, 'DUMBBELL')['conflicts']


def test_one_object_can_switch_hands_without_becoming_a_pair():
    reading = trace(phase(owner='right'), phase(action='lower', owner='left', elbows='bent'), owner='left')
    result = check(plan(), reading, 'DUMBBELL')
    first, last = result['transitions']
    assert first['end']['owner'] == last['start']['owner'] == 'right'
    assert not result['conflicts']


def stroke(role, travel, **changes):
    return phase(**dict(dict(role=role, travel=travel, owner='single', handoff='no', supportHands='0'),
                        **changes))


def test_external_work_tracks_force_and_loaded_endpoint_separately():
    p = plan()
    p['equipment'] = dict(contact='grip')
    rise = stroke('resisted', 'up')
    fall = stroke('return', 'down', elbows='bent', action='lower')
    assert not check(p, trace(fall, rise, elbows='straight'), 'DUMBBELL')['conflicts']
    opposite = trace(dict(rise, travel='down'), dict(fall, travel='up'))
    assert check(p, opposite, 'DUMBBELL')['conflicts']
    opposite['phases'][0]['role'] = 'effort'
    assert not check(p, opposite, 'DUMBBELL')['conflicts']
    assert not check(plan('eccentric'), opposite, 'DUMBBELL')['conflicts']
    horizontal = trace(dict(rise, travel='forward'), dict(fall, travel='back'))
    assert check(p, horizontal, 'DUMBBELL')['review']
    p['equipment'] = dict(contact='handle', anchor='back', gripHands=1, supportHands=0)
    assert not check(p, horizontal, 'PLATELOADEDCABLE')['conflicts']
    p['equipment']['anchor'] = 'forward'
    assert check(p, horizontal, 'PLATELOADEDCABLE')['conflicts']
    p['equipment'].pop('anchor')
    assert not check(p, horizontal, 'PLATELOADEDCABLE')['conflicts']


def test_grip_and_support_are_counted_in_the_same_phase_only():
    double = stroke('effort', 'up', owner='pair')
    release = stroke('return', 'down', action='lower', elbows='bent', owner='none', supportHands='2')
    assert not check(plan(), trace(double, release), 'DUMBBELLS')['conflicts']
    assert check(plan(), trace(dict(double, supportHands='1'), release), 'DUMBBELLS')['conflicts']
    assert not check(plan(), trace(dict(double, supportHands='unknown'), release), 'DUMBBELLS')['conflicts']


def test_known_continuous_grip_cannot_switch_sides_without_transfer():
    lift = stroke('effort', 'up', owner='right')
    lower = stroke('return', 'down', owner='right', action='lower', elbows='bent')
    def transfer(token):
        return check(plan(), trace(dict(lift, handoff=token), lower, owner='left'), 'DUMBBELL')
    assert transfer('no')['conflicts']
    assert transfer('unknown')['review'] and not transfer('unknown')['conflicts']
    assert not transfer('yes')['conflicts']


def test_missing_reset_differs_from_contradictory_return_travel():
    first = stroke('effort', 'up')
    next_step = stroke('effort', 'up', action='raise', elbows='bent')
    result = check(plan(), trace(first, next_step))
    assert result['missing'] and not result['conflicts']
    next_step['role'] = 'return'
    assert check(plan(), trace(first, next_step))['conflicts']
    next_step['travel'] = 'unknown'
    assert not check(plan(), trace(first, next_step))['conflicts']
    next_step.pop('travel')
    assert check(plan(), trace(first, next_step))['missing']


def test_strict_trace_cache_requires_matching_contract_and_full_phases(tmp_path, monkeypatch):
    from exercise_library_generator_pkg import movement_cycle, movement_trace
    from exercise_library_generator_pkg.inventory_cache import InventoryCache
    from test_movement_trace import row

    reader = movement_trace.TraceReader(None)
    cache = InventoryCache(tmp_path, 'offline')
    fresh = trace(stroke('effort', 'up'))
    calls = []

    def collect(rows, *args):
        calls.extend(rows)
        return {r['id']: fresh for r in rows}

    monkeypatch.setattr(movement_trace, 'collect', collect)
    def read():
        return movement_cycle.collect([row()], {}, reader, 1, cache)['r']

    assert read() == read() == fresh
    assert len(calls) == 1
    cache.put_draft(next((tmp_path / 'drafts').glob('*.json')), trace())
    assert read() == fresh and len(calls) == 2
    reader.schema = dict(reader.schema, description='new contract')
    assert read() == fresh and len(calls) == 3
