"""Registry scheduling uses physical receipts, independent of proposal wording and order."""
from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, frontier, prioritize, uncovered
from exercise_library_generator_pkg.plan_cues import compile_cues
from exercise_library_generator_pkg.structured_discovery import discover_scope, enumerate_plans, validate_plan
from test_catalogue_discovery import gear


def test_a_bound_definition_cannot_close_a_second_task_by_name():
    load = gear('load', 'DUMBBELLS')
    plans = enumerate_plans(load, {})
    first = next(p for p in plans if p['joint'] == 'elbow' and p['position'] == 'standing')
    other = next(p for p in plans if p['joint'] == 'shoulder' and p['position'] == 'standing')
    cues = compile_cues(first, load, {})
    row = dict(validate_plan(first, load, {}), name='Ambiguous label', id='old', planningProfile=dict(inferred=cues))
    index = TaskIndex(dict(equipments=[load], accessoryEquipments=[]), [])
    assert index.retain([row], {'old': dict(plan=first, candidate=row, cues=cues)})

    def unexpected(*args):
        raise AssertionError('No unbound library entries need a model comparison')

    receipt = {}
    pending = uncovered([first, other], load, {}, [row], [], unexpected, receipt, index=index)
    assert pending == [other]
    coverage, = receipt['mechanicalCoverage']
    assert coverage['covered'] == [dict(plan=first, name=row['name'], source='retained')]
    assert coverage['libraryRows'] == 0


def test_frontier_is_order_independent_and_rotates_least_visited_tasks():
    load = gear('line', 'PLATELOADEDCABLE', 'SINGLE_HANDLE_ATTACHMENT', 'ADJUSTABLE_PULLEY')
    index = TaskIndex(dict(equipments=[load], accessoryEquipments=[]), [])
    raw = enumerate_plans(load, {})
    plans, coverage = frontier(raw, load, {}, index)
    assert frontier(raw[::-1], load, {}, index) == (plans, coverage)
    assert len(raw) == len(plans) + coverage['equivalentVariants'] + len(coverage['transferHolds'])
    keys = [index.key(dict(equipmentId='line', plan=p)) for p in plans]
    assert len(set(keys)) == len(plans) > 3
    index.record_offers([dict(mechanicalCoverage=[
        dict(equipmentId='line', offeredPlans={'C0': plans[0], 'C1': plans[1]}),
        dict(equipmentId='line', offeredPlans={'C0': plans[0]})])])
    previous = [dict(offeredPlans={'C0': plans[2]})]
    page = prioritize(plans, [], coverage, limit=1, index=index, primary=load, previous=previous)
    assert page[0] not in plans[:3] and coverage['newOffers'] == 1
    assert coverage['remainingUnseen'] == len(plans) - 4
    page = prioritize(plans, [], coverage, limit=len(plans), index=index, primary=load, previous=previous)
    assert page[-1] == plans[0] and plans[1] in page[-3:] and plans[2] in page[-3:]
    assert coverage['remainingUnseen'] == 0


def test_exhausted_scope_does_not_invoke_a_model_or_change_the_registry():
    load = gear('bike', 'CARDIO_MACHINE', 'CARDIO_STATIONARY')
    equipment = dict(equipments=[load], accessoryEquipments=[])
    plans = enumerate_plans(load, {})
    assert plans
    index = TaskIndex(equipment, [dict(name='Prior', equipmentId='bike', plan=p) for p in plans])
    receipt = dict(rejected=[])
    def unexpected(*args):
        raise AssertionError('No eligible tasks remain')

    assert not discover_scope(equipment, {'bike'}, '', '', [], unexpected, receipt, recovery_index=index)
    coverage, = receipt['mechanicalCoverage']
    assert coverage['equipmentId'] == 'bike' and not coverage['offeredPlans']
    assert coverage['remainingUnseen'] == coverage['available'] == 0
    assert coverage['covered'] and not receipt['rejected']


def test_saved_visits_do_not_authorize_coverage_and_merge_idempotently():
    load = gear('load', 'DUMBBELLS')
    equipment = dict(equipments=[load], accessoryEquipments=[])
    plan = enumerate_plans(load, {})[0]
    task = dict(equipmentId='load', plan=plan)
    initial = TaskIndex(equipment, ())
    archive = dict(movementRegistry=initial.record_offers([dict(mechanicalCoverage=[
        dict(equipmentId='load', offeredPlans={'C0':plan})])]))
    restored = TaskIndex(equipment, (), sources=(archive, archive))
    assert restored.visits(task) == 1
    assert not restored.match(task)
    assert restored.visits(dict(task, plan=dict(plan, travel='unknown'))) == 0
