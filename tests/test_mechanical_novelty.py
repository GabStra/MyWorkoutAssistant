from exercise_library_generator_pkg.mechanical_novelty import aliases, offer, signature, uncovered
from exercise_library_generator_pkg.structured_discovery import discover_scope, enumerate_plans
from test_catalogue_discovery import gear


def test_preselection_suppresses_history_across_equivalent_variants():
    primary = gear('load', 'DUMBBELL')
    plans = enumerate_plans(primary, {})
    original = next(p for p in plans if p['pattern'] == 'hinge')
    history = [dict(equipmentId='load', name='A completely different label', plan=original)]
    receipt = {'rejected': []}

    def invoke(messages):
        import json
        data = json.loads(messages[-1]['content'])
        assert 'options' in data
        assert all(signature(p, {}) != signature(original, {}) for p in data['options'].values())
        return '{"selected":[]}'

    discover_scope(dict(equipments=[primary], accessoryEquipments=[]), {'load'}, '', '', [], invoke,
                   receipt, history=history)
    coverage, = receipt['mechanicalCoverage']
    assert coverage['covered'][0]['source'] == 'history'
    assert coverage['equivalentVariants'] > 0
    assert signature(original, {}) == signature(dict(original, target='other', demand='LOW'), {})
    assert signature(original, {}) != signature(dict(original, laterality='alternating'), {})
    assert signature(original, {}) != signature(dict(original, anchor='left'), {})


def test_support_identity_and_contact_are_not_display_names():
    primary = gear('load', 'DUMBBELLS')
    base = enumerate_plans(primary, {})[0]
    supports = {k: dict(id=k, name='Bench') for k in ('A', 'B')}
    def key(slot, role):
        return signature(dict(base, supports={slot: role}), supports)
    assert key('A', 'bench_flat') != key('B', 'bench_flat')
    assert key('A', 'bench_flat') != key('A', 'bench_incline')
    assert key('A', 'balance') == signature(base, {})
    assert signature(dict(base, contact='rope'), {}) == signature(dict(base, contact='bar'), {})
    assert signature(dict(base, contact='rope'), {}) != signature(dict(base, contact='cuff'), {})


def test_conflicting_library_matches_do_not_silently_exclude_multiple_tasks():
    primary = gear('load', 'DUMBBELLS')
    plans = enumerate_plans(primary, {})[:3]
    row = dict(name='Unspecified movement', equipmentId='load', id='entry')
    receipt = {}

    def ask(prompt, data, expected):
        if 'options' in data:
            return dict(M0='L0', M1='L0', M2='nonexistent')
        return dict(M0=True, M1=True)

    result = uncovered(plans, primary, {}, [row], [], ask, receipt)
    coverage, = receipt['mechanicalCoverage']
    assert len(coverage['ambiguous']) == 2 and len(result) == 3
    assert receipt['unresolvedCoverage'][0]['plan'] == plans[2]
    assert offer(result, coverage, limit=1) == [plans[2]]
    assert len(offer(result, coverage)) == 3


def test_confirmation_is_required_and_scoped():
    primary = gear('load', 'DUMBBELLS')
    plan = enumerate_plans(primary, {})[0]
    row = dict(name='Prior', equipmentId='load', id='entry')
    other = dict(row, equipmentId='different')
    for confirmation in (True, False, 'true'):
        def ask(prompt, data, expected):
            if 'library' in data:
                assert len(data['library']) == 1
                return dict(M0='L0')
            if 'prior' in data:
                return dict(P0='R0')
            return dict.fromkeys(expected, confirmation)
        receipt = {}
        available = uncovered([plan], primary, {}, [other, row], [], ask, receipt)
        assert bool(available) == (confirmation is not True)
        result = aliases({'P0': dict(plan=plan, description={'name': 'Alias'})},
                         primary, [row], ask, receipt)
        assert bool(result) == (confirmation is True)


def test_unscoped_name_alone_cannot_eliminate_a_movement():
    def ask(prompt, data, expected):
        return {'P0': 'R0' if 'prior' in data else True}

    receipt = {}
    entry = dict(plan={}, description={'name': 'Rendered'})
    assert not aliases({'P0': entry}, gear('x', 'DUMBBELL'), [{'name': 'Ambiguous'}], ask, receipt)
    assert receipt['aliasReviews'][0]['scoped'] is False


def test_priority_prefers_new_tasks_and_loading_before_minor_variants():
    from exercise_library_generator_pkg.mechanical_novelty import prioritize

    prior = enumerate_plans(gear('load', 'DUMBBELL'), {})[0]
    variant = dict(prior, target='other')
    loading = dict(prior, travel='different')
    task = dict(prior, motion='different')
    coverage = dict(ambiguous=[])
    assert prioritize([variant, loading, task], [prior], coverage, limit=2) == [task, loading]
    assert coverage['priority'] == {'C0': 'action', 'C1': 'loading'}
    coverage['ambiguous'] = [dict(plan=task)]
    assert prioritize([task, variant], [prior], coverage, limit=1) == [variant]


def test_repeated_discovery_pages_unseen_signatures_before_reconsidering_prior_offers():
    primary = gear('load', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT',
                   'ROPE_ATTACHMENT', 'ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'LOW_PULLEY')
    receipt = {'rejected': []}
    seen = set()
    for _ in range(2):
        discover_scope(dict(equipments=[primary], accessoryEquipments=[]), {'load'}, '', '', [],
                       lambda _: '{"selected":[]}', receipt)
        batch = receipt['mechanicalCoverage'][-1]
        offered = [signature(p, {}) for p in batch['offeredPlans'].values()]
        assert len(set(offered)) == len(offered) == 80
        assert batch['outcomes'] == dict.fromkeys(batch['offeredPlans'], 'not_selected')
        new = min(80, batch['available'] - len(seen))
        assert batch['newOffers'] == new
        assert not seen.intersection(offered[:new])
        assert seen.issuperset(offered[new:])
        seen.update(offered)
    assert len(seen) > 80


def test_signature_equivalent_offer_does_not_displace_an_unseen_variant():
    from exercise_library_generator_pkg.mechanical_novelty import prioritize

    prior = enumerate_plans(gear('load', 'DUMBBELL'), {})[0]
    action = dict(prior, motion='different')
    previous = [dict(offeredPlans={'C0': dict(action, demand='LOW', target='other')})]
    coverage = dict(ambiguous=[])
    assert prioritize([action, prior], [prior], coverage, previous=previous, supports={}) == [prior, action]
    assert coverage['priority'] == {'C0': 'variant', 'C1': 'action'}
    assert coverage['newOffers'] == 1


def test_novelty_screen_uses_cited_differences_and_holds_malformed_responses():
    from exercise_library_generator_pkg.mechanical_novelty import screen

    entries = {k: dict(description=dict(name=name), plan={}) for k, name in
               [('A', 'Test-Motion'), ('B', 'New Motion'), ('C', 'Motion'), ('D', 'Variant')]}
    def ask(prompt, data, expected):
        assert set(expected) == {'B', 'C', 'D'}
        return dict(B=dict(closest='N0', difference='force'),
                    C=dict(closest='N8', difference='action'), D='ok')

    receipt = {}
    assert screen(entries, ['test motion'], ask, receipt) == {'B': entries['B']}
    assert sum(r['held'] for r in receipt['noveltyScreen']) == 3
    assert screen(entries, [], ask, {}) == entries


def test_reconsideration_requires_a_shared_change_and_a_matching_verdict():
    from exercise_library_generator_pkg.mechanical_novelty import screen

    base = enumerate_plans(gear('load', 'DUMBBELL'), {})[0]
    moved = dict(base, position='supine', anchor='back', travel='forward')
    entries = {'P2': dict(description=dict(name='Proposed'), plan=moved)}
    prior = dict(plan=base, name='Earlier')
    def check(history, decision):
        def ask(prompt, data, expected):
            if 'P2' in expected:
                return {'P2': dict(closest='N0', difference='repeat')}
            assert 'force' in data['slots']['P0']['comparisons'][0]['changes']
            return {'P0': decision}
        return screen(entries, ['Earlier'], ask, {}, physical_history=history)

    assert check([prior], 'force') == entries
    assert not check([prior], 'sequence')
    assert not check([prior], ['force'])
    assert not check([prior, dict(plan=moved, name='Equivalent')], 'force')
    assert not check([], 'force')


def test_support_alone_needs_corroboration_and_sequence_ignores_hand_count():
    from exercise_library_generator_pkg.mechanical_novelty import physical_axes, corroborated

    base = enumerate_plans(gear('load', 'DUMBBELL'), {})[0]
    axes = physical_axes(base)
    assert not corroborated(axes, {'support'}, [])
    assert not corroborated(axes, {'support'}, [axes])
    assert corroborated(axes, {'support'}, [physical_axes(dict(base, anchor='other'))])
    following = dict(pattern='isolation', joint='elbow', motion='flex', plane='sagittal',
                     travel='up', laterality='unilateral')
    def sequence(stage):
        return physical_axes(dict(base, extension=dict(kind='sequence', following=stage)))
    linked = sequence(following)
    assert corroborated(linked, {'sequence'}, [axes])
    assert not corroborated(linked, {'sequence'}, [sequence(dict(following, laterality='bilateral'))])
    assert corroborated(linked, {'sequence'}, [sequence(dict(following, motion='extend'))])


def test_bearing_hands_distinguish_surface_loading_from_light_balance():
    from exercise_library_generator_pkg.mechanical_novelty import comparisons
    base = dict(enumerate_plans(gear('load', 'DUMBBELL'), {})[0], supports={}, supportHands=0)
    prior = [dict(plan=base, name='Unsupported')]
    assert not comparisons(dict(base, supports={'S1': 'balance'}, supportHands=1), prior, bearing=True)
    loaded = dict(base, supports={'S1': 'bench_flat'}, supportHands=1)
    changes = comparisons(loaded, prior, bearing=True)[0]['changes']
    assert changes['bearingHands'] == [0, 1] and 'support' in changes
    assert not comparisons(loaded, prior + [dict(plan=loaded, name='Existing')], bearing=True)


def test_support_review_distinguishes_body_angle_from_surface_name():
    from exercise_library_generator_pkg.mechanical_novelty import support_review
    plan = dict(torso='resting', position='supine', supports={'S1': 'bench_flat'}, supportHands=0,
                pattern='isolation', joint='shoulder', motion='adduct', mode='effort', laterality='bilateral',
                plane='transverse', travel='up', anchor='none', gripHands=2)
    record = dict(plan=plan, description={'name': 'Proposal'}, difference='repeat', held=True, closest='Older')
    scope = ('a', {'a': 'DUMBBELLS'})
    def compare(previous, answer):
        row = dict(record)
        matches = [dict(name='Older', changes={'support': [['supine', previous, None],
                                                          ['supine', ['bench_flat'], None]]})]
        support_review(row, ['Older'], matches, [], scope, lambda *_: {'P0': answer})
        return row
    assert 'physicalReview' not in compare([], 'orientation')
    assert not compare(['bench_incline'], 'orientation')['held']
    assert compare(['bench_incline'], 'clearance')['held']
    assert compare(['bench_incline'], {'orientation': True})['held']


def test_malformed_novelty_decision_stays_in_review_without_guessing_a_category():
    from exercise_library_generator_pkg.mechanical_novelty import screen
    entries = {k: dict(plan={}, description=dict(name=k)) for k in ('A', 'B')}
    calls = []

    def ask(prompt, data, expected):
        calls.append(set(expected))
        return dict(A=dict(closest='N0', difference='repeat'), B=dict(closest='N0', difference='material'))

    receipt = {}
    assert not screen(entries, ['Older'], ask, receipt, equipment=('id', {}))
    assert calls == [{'A', 'B'}]
    assert [r['difference'] for r in receipt['noveltyScreen']] == ['repeat', 'material']
    assert all(r['held'] for r in receipt['noveltyScreen'])


def test_malformed_cross_implement_match_requires_grounded_support_change():
    from exercise_library_generator_pkg.mechanical_novelty import screen

    base = dict(enumerate_plans(gear('load', 'DUMBBELL'), {})[0], position='standing',
                laterality='unilateral', supportHands=0, supports={}, torso='braced')
    candidate = dict(base, position='seated', supports={'S1': 'bench_flat'})
    entries = {'X': dict(plan=candidate, description=dict(name='Proposed'))}
    peer = dict(name='Peer', equipmentId='line', plan=base)
    kinds = {'line': 'PLATELOADEDCABLE', 'other': 'DUMBBELL'}

    def check(history, decision=None, cited='other', enabled=True):
        def ask(prompt, data, expected):
            if 'X' in expected:
                return {'X': dict(closest='N0', difference='material')}
            assert decision is not None
            assert data['slots']['P0']['suspected'] == 'Peer'
            return {'P0': decision}
        receipt = {}
        kept = screen(entries, ['Unrelated'], ask, receipt, physical_history=history,
                      references=[dict(peer, name='Unrelated', equipmentId=cited)],
                      equipment=('line', kinds), evidence_review=enabled)
        row = receipt['noveltyScreen'][0]
        assert row['closest'] == 'Unrelated'
        if kept:
            assert row['physicalReview']['initial'] == 'material'
            assert row['physicalReview']['comparator'] == 'Peer'
        return kept

    assert check([peer], 'stability') == entries
    for invalid in ('repeat', 'force', ['stability']):
        assert not check([peer], invalid)
    assert not check([peer], enabled=False)
    assert not check([peer], cited='line')
    assert not check([peer], cited='missing')
    assert not check([peer, dict(peer, plan=candidate)])
    assert not check([dict(peer, plan=dict(base, plane='different'))])
    assert not check([dict(peer, equipmentId='other')])
    assert not check([dict(name='Inferred', plan=base)])


def test_normalized_plan_identity_protects_material_geometry_and_scope():
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex
    from exercise_library_generator_pkg.structured_discovery import resources
    equipment = dict(equipments=[gear('a', 'DUMBBELL'), gear('b', 'DUMBBELLS'), gear('c', 'BARBELL'),
                                 gear('d', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')],
                     accessoryEquipments=[gear('bench', 'ACCESSORY', 'FLAT_BENCH', 'INCLINE_BENCH')])
    _, supports = resources(equipment, set())
    plans = enumerate_plans(equipment['equipments'][1], supports)
    plan = next(p for p in plans if p['joint'] == 'elbow' and p['motion'] == 'flex'
                and p['position'] == 'seated' and p['supports'] == {'S0': 'bench_flat'})
    prior = dict(equipmentId='b', name='Older label', plan=plan)
    proposed = dict(equipmentId='a', name='Unrelated label', plan=plan)
    index = TaskIndex(equipment, [prior])
    assert index.match(proposed)['normalizedFields'] == ['equipmentId']
    inclined = dict(plan, supports={'S0': 'bench_incline'})
    assert index.match(dict(prior, plan=inclined))['normalizedFields'] == ['supports']
    assert not index.match(dict(proposed, equipmentId='c'))
    assert not index.match(dict(proposed, equipmentId='d', plan=dict(plan, anchor='down', contact='rope')))
    for change in (dict(laterality='unilateral', gripHands=1), dict(position='standing', supports={}),
                   dict(plane='frontal'), dict(torso='resting'), dict(travel='down'),
                   dict(extension=dict(kind='sequence', following={})), dict(motion='extend')):
        assert not index.match(dict(proposed, plan=dict(plan, **change)))

    press = next(p for p in plans if p['pattern'] == 'horizontal_press' and p['position'] == 'supine'
                 and p['supports'] == {'S0': 'bench_flat'})
    index.add(dict(prior, plan=press))
    assert not index.match(dict(proposed, plan=press))
    assert not index.match(dict(prior, plan=dict(press, supports={'S0': 'bench_incline'})))


def test_retained_plan_requires_matching_identity_and_unmodified_cues():
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex
    from exercise_library_generator_pkg.plan_cues import compile_cues
    from exercise_library_generator_pkg.structured_discovery import validate_plan
    primary = gear('load', 'DUMBBELLS')
    equipment = dict(equipments=[primary], accessoryEquipments=[])
    plan = next(p for p in enumerate_plans(primary, {}) if p['joint'] == 'elbow' and p['position'] == 'standing')
    cues = compile_cues(plan, primary, {})
    row = dict(validate_plan(plan, primary, {}), name='Movement', id='old', planningProfile=dict(inferred=cues))
    record = dict(plan=plan, candidate=row, cues=cues)
    index = TaskIndex(equipment, [])
    assert not index.retain([dict(row, name='Changed')], {'old': record})
    assert not index.retain([row], {'old': dict(record, cues=dict(cues, setupCue='Changed'))})
    assert not index.retain([row], {'wrong': record})
    assert index.retain([row], {'old': record}) == {'old': record}
    assert index.match(dict(row, plan=plan))['previous']['source'] == 'retained'


def test_recovery_requires_opposite_loaded_paths_and_respects_existing_matches():
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, recover_held
    line = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'LOW_PULLEY')
    equipment = dict(equipments=[line], accessoryEquipments=[])
    plans = [p for p in enumerate_plans(line, {}) if p['pattern'] == 'row'
             and p['position'] == 'standing' and p['gripHands'] == 1]
    straight, = [p for p in plans if 'extension' not in p]
    high, low = [p for p in plans if 'extension' in p]
    held = dict(held=True, difference='repeat', closest='Existing', plan=low,
                description=dict(name='Alternative'))
    def check(record, *history):
        index = TaskIndex(equipment, [dict(name='Existing', equipmentId='line', plan=p) for p in history])
        return recover_held(record, line, index, [])

    assert not check(held)
    assert not check(held, straight)
    assert not check(held, high, straight)
    assert not check(held, high, low)
    assert not check(dict(held, closest='Alternative'), high)
    assert check(held, high)
    assert held['recoveryReview']['decision'] == 'reversed_component'
    assert not held['held']


def test_recovered_alias_keeps_neighbor_evidence_separate():
    import pytest
    prior = dict(name='Original', equipmentId='line')
    peer = dict(name='Other', plan={'position': 'standing'})
    def ask(prompt, data, keys):
        if 'proposals' in data:
            return {'a': 'R0'}
        pair = data['pairs']['a']
        assert pair['previousPlans'] == []
        assert pair['neighbours'] == [peer]
        return {'a': 'false'}

    with pytest.raises(ValueError, match='Malformed recovered alias'):
        aliases({'a': {}}, gear('line', 'PLATELOADEDCABLE'), [prior], ask, {},
                recovery={'a': dict(comparisons=[peer])})


def test_stance_only_match_requires_same_unsupported_braced_isolation():
    from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, normalized_task
    line = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY', 'HIGH_PULLEY', 'LOW_PULLEY')
    inventory = dict(equipments=[line], accessoryEquipments=[])
    plans = enumerate_plans(line, {})
    for joint in ('elbow', 'shoulder'):
        standing = next(p for p in plans if p['position'] == 'standing' and p['joint'] == joint
                        and p['pattern'] == 'isolation' and not p.get('extension'))
        kneeling = dict(standing, position='kneeling')
        prior = dict(name='Original', equipmentId='line', plan=standing)
        index = TaskIndex(inventory, [prior])
        match = index.match(dict(prior, name='Different words', plan=kneeling))
        assert match['normalizedFields'] == ['position']
        assert match['previous']['plan'] == standing and kneeling['position'] == 'kneeling'
        for change in (dict(position='seated'), dict(anchor='forward'), dict(travel='back'),
                       dict(laterality='alternating'), dict(plane='other')):
            assert not index.match(dict(prior, plan=dict(kneeling, **change)))

    def key(plan):
        return normalized_task(plan, line, {'S0': dict(id='support')})
    for change in (dict(joint='hip'), dict(pattern='row'), dict(torso='moving'),
                   dict(supports={'S0': 'balance'}, supportHands=1),
                   dict(extension={'kind': 'base'}), dict(extension={'kind': 'sequence'})):
        assert key(dict(standing, **change)) != key(dict(kneeling, **change))
