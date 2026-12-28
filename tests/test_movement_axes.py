from exercise_library_generator_pkg import movement_cycle as cycle, movement_identity as identity
from test_movement_cycle import plan, stroke
from test_movement_trace import trace


def test_cable_force_projects_to_the_observed_axis_and_preserves_contradictions():
    p = plan()
    p['equipment'] = dict(contact='handle', anchor='back', gripHands=1, supportHands=0)
    p['movement']['extension'] = dict(kind='diagonal', anchor=['back', 'up'], travel=['forward', 'down'])
    first = stroke('resisted', 'down')
    last = stroke('return', 'up', action='lower', elbows='bent')
    result = cycle.check(p, trace(first, last), 'PLATELOADEDCABLE')
    assert [s['externalWork'] for s in result['transitions']] == ['opposes', 'assists']
    assert not result['review'] and not result['conflicts']
    opposite = trace(dict(first, travel='up'), dict(last, travel='down'))
    assert cycle.check(p, opposite, 'PLATELOADEDCABLE')['conflicts']
    off_axis = trace(dict(first, travel='left'), dict(last, travel='right'))
    assert cycle.check(p, off_axis, 'PLATELOADEDCABLE')['review']


def test_split_stance_can_finish_upright_but_other_endpoint_changes_stay_visible():
    down = stroke('effort', 'down', position='split', action='lower')
    up = stroke('return', 'up', position='standing', action='raise', elbows='bent')
    result = cycle.check(plan(), trace(down, up, position='split'))
    assert not result['review']
    assert cycle.check(plan(), trace(down, dict(up, position='seated'), position='split'))['review']
    assert cycle.check(plan(), trace(down, dict(up, elbows='straight'), position='split'))['review']


def test_leg_drive_is_independent_of_grip_count_but_requires_positive_evidence():
    evidence = dict(stance='split', laterality='bilateral', actions=[['knee', 'extension']],
                    strokes=[('raise', 'up', 'pair')])
    def resolve(cue, **changes):
        row = dict(planningProfile=dict(inferred=dict(executionCue=cue)))
        return identity.working_identity(row, dict(evidence, **changes))['laterality']

    cue = 'Press through your leading heel to rise.'
    assert resolve(cue) == 'unilateral'
    assert resolve(cue, actions=[['elbow', 'extension']]) == 'bilateral'
    assert resolve('Stand tall with a weight in each hand.') == 'bilateral'
    assert resolve('Do not press through your leading heel.') == 'bilateral'
    assert resolve(cue + ' Switch sides each time.') == 'bilateral'


def test_suspension_load_site_ambiguity_only_allows_nomination():
    held = dict(actions=[['elbow', 'flexion']], support='suspended', loadSite='hands')
    body = dict(held, loadSite='body')
    assert identity.compatible(held, body)
    assert not identity.compatible(held, dict(body, support='floor'))
    assert not identity.compatible(held, dict(body, loadSite='hips'))
    assert not identity.links(dict(physicalIdentities={'a': held, 'b': body}))
