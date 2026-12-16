from workout_generator_pkg.progression_runway import progression_evidence
from workout_generator_pkg.session_estimates import assess, elapsed, fits_time, recorded_intervals, timing_samples


def test_confidence_distinguishes_stale_headroom_from_recent_performance():
    logs = [dict(date=date, endReason='COMPLETED', record=dict(loadKg=50, actualReps=7))
            for date in ('2026-01-01', '2026-01-08', '2026-01-15')]
    row = dict(loadHeadroom=dict(latestSessionHeaviestLoadKg=50, maximumSelectableLoadKg=100,
                                 nextHigherSelectableLoadKg=52),
               candidateConfigurationHistory=dict(sources=[dict(sourceMovementRelation='same_definition',
                                                                matchingConfigurationPerformances=logs)]))
    recent, stale = [progression_evidence(dict(row, daysSinceLatestSession=age), dict(minReps=6, maxReps=8))
                     for age in (10, 160)]
    assert recent['runway'] == stale['runway'] == 'available'
    assert (recent['confidence'], stale['confidence']) == ('high', 'low')


def test_recorded_windows_exclude_skips_and_use_session_median():
    rows = [dict(id=i, startTime='2026-01-01T10:00:00', endTime=f'2026-01-01T10:00:{s}',
                 setData=dict(type='WeightSetData'), skipped=i == 4) for i, s in enumerate((25, 30, 55, 10), 1)]
    sessions = [dict(endReason='COMPLETED', performances=[dict(executionContext=dict(type='straightSets'),
                record=dict(setHistoryId=r['id'], actualReps=8))]) for r in rows]
    result = timing_samples(dict(sessions=sessions), recorded_intervals(rows))
    assert result['recordedSessions'] == 3 and result['secondsPerSet'] == 30


def test_time_cap_counts_extra_equipment_changes_despite_equal_recovery():
    defs = {r: dict(equipmentId=gear) for r, gear in zip('abc', '112')}
    def estimate(order):
        day = dict(exercises=[dict(definition_id=r, numWorkSets=2, minReps=8, maxReps=10,
                                   restBetweenSetsSeconds=60, restAfterExerciseSeconds=0) for r in order])
        return elapsed(day, defs, {}, {})
    a, b = estimate('abc'), estimate('acb')
    assert a['recoverySeconds'] == b['recoverySeconds']
    assert not fits_time([a], [b])


def test_repeated_tissue_use_across_week_boundary_counts_more_with_shorter_gap():
    defs = dict(a=dict(trainingMuscles=dict(primary=['abs'])), b=dict(trainingMuscles=dict(primary=['calves'])))
    def score(last):
        days = [dict(trainingDays=[i], exercises=[dict(definition_id=r, numWorkSets=2)])
                for i, r in [(1, 'a'), (3, 'b'), (last, 'a')]]
        return assess(days, defs, [], {})['carryover']
    assert score(7) > score(5) > 0


def test_recovery_probe_can_shift_reps_but_not_add_reps_or_transfer_rest():
    from workout_generator_pkg.session_budget import within_budget

    def day(index, reps, rest):
        return dict(trainingDays=[index], exercises=[dict(minReps=reps, maxReps=reps+2,
                    numWorkSets=2, restBetweenSetsSeconds=rest, restAfterExerciseSeconds=0,
                    generateWarmUpSets=False)])

    source = [day(1, 8, 120), day(3, 10, 90)]
    shifted = [day(1, 10, 90), day(3, 8, 90)]
    assert not within_budget(source, shifted)
    assert within_budget(source, shifted, redistribute_reps=True)
    for extra in [day(3, 9, 90), day(3, 8, 120)]:
        assert not within_budget(source, [shifted[0], extra], redistribute_reps=True)
