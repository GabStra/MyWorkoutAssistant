from exercise_motion_pkg import sole_transition as st
from exercise_motion_pkg import controlled_motion as motion, fit_runtime, loop_cycles


def test_stationary_batch_requires_flanks_and_independent_material_proof():
    rows = [dict(outputFrameIndex=i, heelMotion='stationary', forefootMotion='stationary',
                 contactState='forefoot_ground' if 4 <= i < 8 else 'full_sole_ground')
            for i in range(10)]
    finding = dict(frameObservations=rows, confirmed=True, reviewedFrameCount=len(rows),
                   decisions=['stationary_' + row['contactState'] for row in rows[::2]])
    interval, = st.suspect_intervals(finding, 2, 2)
    finding['boundaryReviews'] = [dict(interval, sole='grounded_throughout')]
    evidence = dict(stationarySoleIntervalReview=dict(framesPerChunk=2, feet={'left': finding}))
    assert st.reconcile(evidence, lambda value: value) is evidence
    rows[5]['heelMotion'] = 'moving'
    assert not list(st.suspect_intervals(finding, 2, 2))
    rows[5]['heelMotion'] = 'stationary'
    finding['decisions'][-1] = 'stationary_forefoot_ground'
    assert not list(st.suspect_intervals(finding, 2, 2))


def test_only_exact_pose_conflicts_are_reused(monkeypatch, tmp_path):
    choice = dict(startFrame=10, stopFrameExclusive=50)
    payload = dict(frames=[None]*100, loop=dict(enabled=True), observedCycleProposals=[choice],
                   sourceCyclePreflight=[dict(selection=choice, passed=True)])
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics', lambda *a, **k: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda src, sel: dict(src, loopCycleSelection=sel))
    calls = []

    def fit(candidate, **kwargs):
        calls.append(candidate)
        return candidate, dict(applied=False, reason='support_initialization_joint_plant_infeasible',
                               supportInitializationTimedOut=bool(candidate.get('changed')),
                               supportInitializationSolver=dict(feasible=False,
                                   reason='left_contact_target_changes_source_foot_pose'))

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    with fit_runtime.candidate_fit_session(tmp_path):
        motion._fit_observed_cycles(payload, timeout_seconds=360.)
        count = len(calls)
        assert count
        motion._fit_observed_cycles(payload, timeout_seconds=400.)
        assert len(calls) == count
        for _ in range(2):
            motion._fit_observed_cycles(dict(payload, changed=True), timeout_seconds=360.)
            assert len(calls) > count
            count = len(calls)
