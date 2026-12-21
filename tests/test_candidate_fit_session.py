import json
from pathlib import Path
from time import monotonic

import numpy as np
import pytest

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg import anatomical_repair as anatomy
from exercise_motion_pkg import fit_runtime
from exercise_motion_pkg.infrastructure import fit_slots


@pytest.fixture(autouse=True)
def admitted_cycle_geometry(monkeypatch):
    # Scheduling fixtures have no skeleton; geometry admission has its own regressions.
    from exercise_motion_pkg import loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *_args, **_kwargs: {'passed': True})


@pytest.mark.parametrize('caller_budget', [360., 250.])
def test_source_supported_baseline_funds_correction_with_one_shared_budget(monkeypatch, caller_budget):
    from exercise_motion_pkg.bake_and_rank import baseline_source_articulation_fit_timeout_seconds

    now, calls = [0.], []
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    monkeypatch.setattr(fit_runtime, 'monotonic', lambda: now[0])

    def fit(current, **kwargs):
        allowance = kwargs['timeout_seconds']
        calls.append(allowance)
        now[0] += allowance + (0.25 if len(calls) == 1 else 0.)
        return current, {'applied': False, 'reason': 'fit_validation_failed'}

    monkeypatch.setattr(motion, '_fit_observed_cycles', fit)
    with fit_runtime.candidate_fit_session(budget_seconds=360.) as session:
        baseline_budget = baseline_source_articulation_fit_timeout_seconds(
            caller_budget, variant_id='adaptive-baseline', source_support_evidence={})
        motion._fit_candidate_motion({'variant': 'baseline'}, timeout_seconds=baseline_budget)
        correction_budget = fit_runtime.candidate_fit_timeout_seconds(caller_budget - now[0])
        assert correction_budget >= motion.SOURCE_CONFIRMED_CYCLE_MINIMUM_BUDGET_SECONDS
        motion._fit_candidate_motion({'variant': 'correction'}, timeout_seconds=correction_budget)
        assert session.remaining() == pytest.approx(360. - caller_budget)

    assert calls == pytest.approx([caller_budget - 120., 119.75])
    assert now[0] == pytest.approx(caller_budget)


@pytest.mark.parametrize('budget,support,variant,expected', [
    (100., {}, 'adaptive-baseline', 100.),
    (0., {}, 'adaptive-baseline', 0.),
    (360., None, 'adaptive-baseline', 360.),
    (360., {}, 'other', 360.),
    (None, {}, 'adaptive-baseline', None),
])
def test_baseline_reserve_preserves_short_or_unbounded_caller_budget(budget, support, variant, expected):
    from exercise_motion_pkg.bake_and_rank import baseline_source_articulation_fit_timeout_seconds

    assert baseline_source_articulation_fit_timeout_seconds(
        budget, variant_id=variant, source_support_evidence=support) == expected


def test_source_confirmed_cycle_precedes_full_interval_with_shared_budget(monkeypatch):
    from exercise_motion_pkg import loop_cycles

    choice = {'startFrame': 10, 'stopFrameExclusive': 50}
    payload = {'frames': [None] * 100, 'loop': {'enabled': True},
               'observedCycleProposals': [choice],
               'sourceCyclePreflight': [{'selection': choice, 'passed': True}]}
    now, calls = [0.], []
    succeeds = [True]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda p, c: {**p, 'loopCycleSelection': c})

    def fit(candidate, **kwargs):
        calls.append((candidate.get('loopCycleSelection'), kwargs['timeout_seconds']))
        elapsed = 40. if succeeds[0] else kwargs['timeout_seconds']
        now[0] += elapsed
        return candidate, {'applied': succeeds[0], 'reason': 'validated_controlled_motion'
                           if succeeds[0] else 'fit_validation_failed',
                           'checks': {'loopSeam': succeeds[0]}, 'elapsedSeconds': elapsed}

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=273.)
    assert calls == [(choice, 110.)]
    assert report['applied'] and report['elapsedSeconds'] == 40.
    assert report['cycleSelectionAttempts'][0]['sourceConfirmedFirst']
    succeeds[0] = False
    calls.clear()
    now[0] = 0.
    result, report = motion._fit_observed_cycles(payload, timeout_seconds=273.)
    assert calls == [(choice, 110.), (None, 163.)]
    assert now[0] == 273.
    assert result is payload and not report['applied']


def test_source_incomplete_cycle_preflight_skips_optimizer(monkeypatch):
    choice = {'startFrame': 10, 'stopFrameExclusive': 50}
    payload = {
        'frames': [None] * 100,
        'loop': {'enabled': True},
        'observedCycleProposals': [],
        'sourceCyclePreflight': [{
            'selection': choice,
            'passed': False,
            'sourcePhase': {
                'required': True,
                'passed': False,
                'reason': 'source_pose_no_complete_repetition_cycle',
            },
            'outputPhase': {'required': True, 'passed': True},
            'proposalDiagnostics': {'boundaryMotion': {
                'passed': False, 'failureOwner': 'source',
                'rejectionReasons': ['source_boundary_tangents_incompatible'],
            }},
        }],
    }

    def unexpected_fit(*args, **kwargs):
        raise AssertionError('source-incomplete cycles should not enter trajectory fitting')

    monkeypatch.setattr(motion, '_fit_controlled_motion', unexpected_fit)
    result, report = motion._fit_observed_cycles(payload, timeout_seconds=360.)

    assert result is payload
    assert report['reason'] == 'source_cycle_preflight_rejected'
    assert report['retainedIntervalFit'] is False
    assert report['cycleSelectionAttempts'] == []
    assert report['sourceCyclePreflight'] == payload['sourceCyclePreflight']
    assert report['boundaryMotion']['failureOwner'] == 'source'


def test_repeated_unreachable_support_conflict_reserves_retained_interval(monkeypatch):
    from exercise_motion_pkg import loop_cycles

    choices = [
        {'startFrame': start, 'stopFrameExclusive': start + 40}
        for start in (10, 20, 30)
    ]
    payload = {
        'frames': [None] * 100,
        'loop': {'enabled': True},
        'observedCycleProposals': choices,
        'sourceCyclePreflight': [{'selection': choices[0], 'passed': True}],
    }
    now = [0.]
    calls = []
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    monkeypatch.setattr(
        loop_cycles,
        'slice_loop_cycle',
        lambda source, choice: {**source, 'loopCycleSelection': choice},
    )

    def fit(candidate, **kwargs):
        selection = candidate.get('loopCycleSelection')
        calls.append(selection)
        now[0] += 10.
        return candidate, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'termination': 'unreachable_conflict' if selection == choices[1] else 'time_budget',
            'checks': {
                'anatomy': False,
                'contacts': False,
                'bodySupport': False,
                'trajectoryFit': False,
                'rootTravel': True,
            },
            'elapsedSeconds': 10.,
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=360.)

    assert calls == [choices[0], choices[1], None]
    assert report['cycleRetryStopReason'] == 'repeated_unreachable_support_conflict'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_candidate_budget_covers_distinct_variants_and_reuses_exact_fit(monkeypatch):
    now = [0.]
    monkeypatch.setattr(fit_runtime, 'monotonic', lambda: now[0])
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    calls = []

    def fit(payload, **kwargs):
        calls.append(kwargs['timeout_seconds'])
        now[0] += 60.
        return payload, {'applied': False, 'reason': 'fit_validation_failed',
                         'checks': {'anatomy': True, 'contacts': False}}

    monkeypatch.setattr(motion, '_fit_observed_cycles', fit)
    with fit_runtime.candidate_fit_session(budget_seconds=100.) as session:
        motion.fit_controlled_motion({'frames': [], 'variant': 1}, timeout_seconds=100.)
        _, reused = motion.fit_controlled_motion({'frames': [], 'variant': 1}, timeout_seconds=39.)
        assert reused['reusedCandidateFit']
        motion.fit_controlled_motion({'frames': [], 'variant': 2})
        _, exhausted = motion.fit_controlled_motion({'frames': [], 'variant': 3})
        assert exhausted['budgetOwner'] == 'candidate'
        assert session.fit_calls == 2
    assert calls == [100., 40.]
    assert fit_runtime.current_fit_session() is None


def test_completed_rejection_reuses_queue_jitter_but_retries_unfinished_or_better_funded_routes():
    report = {'reason': 'fit_validation_failed', 'checks': {'bodySupport': False},
              'candidateFitBudget': {'allocatedSeconds': 239.9997}}
    assert motion._completed_fit_reusable(report, 239.9998)
    assert not motion._completed_fit_reusable(report, 360.)
    report['cycleSelectionAttempts'] = [
        {'reason': 'retained_interval_skipped_insufficient_validation_budget'}]
    assert not motion._completed_fit_reusable(report, 239.)


def test_incomplete_candidate_fit_retries_with_remaining_session_budget(monkeypatch):
    now = [0.]
    monkeypatch.setattr(fit_runtime, 'monotonic', lambda: now[0])
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    calls = []

    def fit(payload, **kwargs):
        calls.append(kwargs['timeout_seconds'])
        now[0] += 60. if len(calls) == 1 else 10.
        report = ({'applied': False, 'reason': 'fit_timeout'} if len(calls) == 1 else
                  {'applied': False, 'reason': 'fit_validation_failed',
                   'checks': {'anatomy': True, 'contacts': False}})
        return payload, report

    monkeypatch.setattr(motion, '_fit_observed_cycles', fit)
    payload = {'frames': [], 'variant': 'incomplete-retry'}
    with fit_runtime.candidate_fit_session(budget_seconds=100.) as session:
        _, first = motion.fit_controlled_motion(payload)
        assert first['reason'] == 'fit_timeout'
        _, second = motion.fit_controlled_motion(payload)
        assert second['reason'] == 'fit_validation_failed'
        assert not second.get('reusedCandidateFit')
        _, reused = motion.fit_controlled_motion(payload)
        assert reused['reusedCandidateFit']
        assert calls == [100., 40.]
        assert session.fit_calls == 2
    assert fit_runtime.current_fit_session() is None


def test_observed_cycle_attempts_prefer_top_cycle_budget(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += kwargs['timeout_seconds']
        return payload, {'applied': False, 'reason': 'fit_timeout', 'elapsedSeconds': kwargs['timeout_seconds']}

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'start': 0, 'end': 10}, {'start': 5, 'end': 15}])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice})
    payload = {'frames': [None] * 60, 'loop': {'enabled': True}}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=100.)
    # The retained interval cannot consume the reserved crop allowance; spend
    # the remaining 45 seconds on one crop instead of stranding that budget.
    assert received == [55., 45.]
    # The explicit bounded-fallback skip reason is preserved instead of the
    # old generic label.
    assert report['reason'] == 'retained_interval_skipped_insufficient_validation_budget'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}
    assert report['cycleSelectionAttempts'][-1]['reason'] == (
        'retained_interval_skipped_insufficient_validation_budget')


def test_observed_cycle_skips_later_cycles_after_seam_only_near_miss(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += 5.
        return payload, {
            'applied': False,
            'reason': 'loop_requires_cycle_repair',
            'elapsedSeconds': 5.,
            'checks': {
                'trajectoryFit': True,
                'rootTravel': True,
                'jointRange': True,
                'loopSeam': False,
                'playback': False,
            },
            # Within 2× limit → early-stop (near-miss).
            'playback': {
                'seamStepExcessMeters': 0.005,
                'seamStepExcessLimitMeters': 0.003,
            },
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'startFrame': 2, 'stopFrameExclusive': 40, 'score': 0.1},
        {'startFrame': 10, 'stopFrameExclusive': 50, 'score': 0.2},
    ])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice,
                                                 'frames': payload.get('frames')})
    payload = {'frames': [None] * 60, 'loop': {'enabled': True}, 'fps': 30.0}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=400.)
    assert received == [120., 395.]
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_observed_cycle_tries_next_when_seam_excess_far_from_limit(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += 5.
        return payload, {
            'applied': False,
            'reason': 'loop_requires_cycle_repair',
            'elapsedSeconds': 5.,
            'checks': {
                'trajectoryFit': True,
                'rootTravel': True,
                'jointRange': True,
                'loopSeam': False,
                'playback': False,
            },
            # ≫2× limit → try next ranked cycle.
            'playback': {
                'seamStepExcessMeters': 0.025,
                'seamStepExcessLimitMeters': 0.003,
                'seamVelocityMismatchMetersPerSecond': 0.2,
                'seamVelocityMismatchLimitMetersPerSecond': 0.2,
            },
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'startFrame': 2, 'stopFrameExclusive': 40, 'score': 0.1},
        {'startFrame': 10, 'stopFrameExclusive': 50, 'score': 0.2},
    ])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice,
                                                 'frames': payload.get('frames'),
                                                 'fps': payload.get('fps')})
    payload = {'frames': [None] * 60, 'loop': {'enabled': True}, 'fps': 30.0}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=400.)
    assert received == [120., 120., 390.]
    assert report['reason'] == 'loop_requires_cycle_repair'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_observed_cycle_tries_next_when_seam_velocity_far_from_limit(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += 5.
        return payload, {
            'applied': False,
            'reason': 'loop_requires_cycle_repair',
            'elapsedSeconds': 5.,
            'checks': {
                'trajectoryFit': True,
                'rootTravel': True,
                'jointRange': True,
                'loopSeam': False,
                'playback': False,
            },
            # Step near-miss but velocity ≫2× → still try next cycle.
            'playback': {
                'seamStepExcessMeters': 0.004,
                'seamStepExcessLimitMeters': 0.003,
                'seamVelocityMismatchMetersPerSecond': 0.75,
                'seamVelocityMismatchLimitMetersPerSecond': 0.2,
            },
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'startFrame': 2, 'stopFrameExclusive': 40, 'score': 0.1},
        {'startFrame': 10, 'stopFrameExclusive': 50, 'score': 0.2},
    ])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice,
                                                 'frames': payload.get('frames'),
                                                 'fps': payload.get('fps')})
    payload = {'frames': [None] * 60, 'loop': {'enabled': True}, 'fps': 30.0}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=400.)
    assert received == [120., 120., 390.]
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_observed_cycle_tries_next_when_non_seam_failure_leaves_budget(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += 5.
        return payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'elapsedSeconds': 5.,
            'checks': {'jointRange': False, 'trajectoryFit': True, 'rootTravel': True},
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'startFrame': 0, 'stopFrameExclusive': 12}, {'startFrame': 5, 'stopFrameExclusive': 17}])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice,
                                                 'frames': payload.get('frames')})
    payload = {'frames': [None] * 12, 'loop': {'enabled': True}, 'fps': 30.0}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=400.)
    assert received == [120., 120., 390.]
    assert report['reason'] == 'fit_validation_failed'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_observed_cycle_skips_later_cycles_after_hard_trajectory_root_failure(monkeypatch):
    now = [0.]
    monkeypatch.setattr(motion, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        now[0] += 5.
        return payload, {
            'applied': False,
            'reason': 'fit_validation_failed',
            'elapsedSeconds': 5.,
            'checks': {'trajectoryFit': False, 'rootTravel': False, 'loopSeam': True},
        }

    monkeypatch.setattr(motion, '_fit_controlled_motion', fit)
    import exercise_motion_pkg.loop_cycles as loop_cycles
    monkeypatch.setattr(loop_cycles, 'cycle_boundary_motion_metrics',
                        lambda *args, **kwargs: {'passed': True})
    monkeypatch.setattr(loop_cycles, 'rank_loop_cycles', lambda payload, max_candidates=3, **_kwargs: [
        {'startFrame': 0, 'stopFrameExclusive': 12}, {'startFrame': 5, 'stopFrameExclusive': 17}])
    monkeypatch.setattr(loop_cycles, 'slice_loop_cycle',
                        lambda payload, choice: {**payload, 'loopCycleSelection': choice,
                                                 'frames': payload.get('frames')})
    payload = {'frames': [None] * 12, 'loop': {'enabled': True}, 'fps': 30.0}
    _, report = motion._fit_observed_cycles(payload, timeout_seconds=400.)
    assert received == [120., 395.]
    assert report['reason'] == 'fit_validation_failed'
    assert report['cycleSelectionAttempts'][-1]['selection'] == {'kind': 'retained_interval'}


def test_controlled_fit_unusable_for_more_preview_work():
    assert motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': False, 'reason': 'fit_validation_failed'})
    assert motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': False, 'reason': 'fit_timeout'})
    assert motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': False, 'reason': 'other', 'checks': {'trajectoryFit': False, 'rootTravel': False}})
    assert motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': False, 'reason': 'loop_requires_cycle_repair', 'checks': {'loopSeam': False}})
    assert motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': False, 'reason': 'retained_interval_skipped_after_persistent_source_spine_fold'})
    assert not motion.controlled_fit_unusable_for_more_preview_work(
        {'applied': True, 'reason': 'validated_controlled_motion'})

def test_candidate_fit_can_use_remaining_session_beyond_single_fit_floor(monkeypatch):
    now = [0.]
    monkeypatch.setattr(fit_runtime, 'monotonic', lambda: now[0])
    received = []

    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        return payload, {'applied': False, 'reason': 'fit_timeout'}

    monkeypatch.setattr(motion, '_fit_observed_cycles', fit)
    with fit_runtime.candidate_fit_session(budget_seconds=300.):
        motion.fit_controlled_motion({'frames': [None] * 60})
    # Frame-scaled base is 180s; multi-cycle allocation may use up to 2x when session remains.
    assert received == [300.]


def test_finalization_priority_prefers_kept_candidate_workspace(tmp_path, monkeypatch):
    import threading
    # Force a single slot so priority ordering is observable under contention.
    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 1)
    order = []
    blocker = threading.Event()
    prioritized_started = threading.Event()

    def run_fit(label, workspace):
        with fit_runtime.candidate_fit_session(workspace):
            with fit_runtime.cpu_fit_slot():
                order.append(f'{label}:enter')
                if label == 'other':
                    prioritized_started.wait(5)
                    blocker.wait(5)
                order.append(f'{label}:leave')

    other = threading.Thread(target=run_fit, args=('other', tmp_path / 'other'))
    other.start()
    assert any(item == 'other:enter' for item in order) or other.is_alive()
    # Wait until the non-priority holder owns the slot.
    for _ in range(50):
        if 'other:enter' in order:
            break
        threading.Event().wait(0.05)
    kept = tmp_path / 'kept'
    def run_priority():
        with fit_runtime.prioritize_fit_workspaces([kept]):
            prioritized_started.set()
            run_fit('kept', kept)
    priority = threading.Thread(target=run_priority)
    priority.start()
    # Non-priority follower must not overtake the prioritized workspace once the holder finishes.
    follower = threading.Thread(target=run_fit, args=('follower', tmp_path / 'follower'))
    follower.start()
    threading.Event().wait(0.2)
    blocker.set()
    other.join(5)
    priority.join(5)
    follower.join(5)
    assert order.index('kept:enter') < order.index('follower:enter')


def test_finalization_priority_allows_every_listed_candidate_workspace(tmp_path, monkeypatch):
    """Regression for Reverse Hyper hang: only prioritizing candidate 1/N
    left candidate 2 blocked forever inside the same finalize context."""
    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 1)
    first = tmp_path / 'cand-1'
    second = tmp_path / 'cand-2'
    entered = []

    with fit_runtime.prioritize_fit_workspaces([first, second]):
        with fit_runtime.candidate_fit_session(first):
            with fit_runtime.cpu_fit_slot():
                entered.append('first')
        with fit_runtime.candidate_fit_session(second):
            with fit_runtime.cpu_fit_slot():
                entered.append('second')

    assert entered == ['first', 'second']


def test_unowned_finalization_fit_is_not_held_behind_priority_gate(tmp_path, monkeypatch):
    """A fit without workspace identity cannot be classified as lower priority."""
    import threading

    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 1)
    monkeypatch.setattr(fit_slots, 'PRIORITY_BLOCK_GRACE_SECONDS', 5.0)
    entered = threading.Event()
    waited = []

    def run_unowned_fit():
        with fit_runtime.cpu_fit_slot() as queue_wait:
            waited.append(queue_wait)
            entered.set()

    with fit_runtime.prioritize_fit_workspaces([tmp_path / 'finalizing-candidate']):
        worker = threading.Thread(target=run_unowned_fit, daemon=True)
        worker.start()
        assert entered.wait(0.5), 'unowned finalization fit stalled behind workspace priority'
        worker.join(1)

    assert waited and waited[0] < 0.5


def test_speculative_fit_yields_when_any_final_is_prioritized(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 1)
    order = []
    speculative_entered = threading.Event()
    other_priority_armed = threading.Event()
    speculative_left = threading.Event()

    def run_speculative():
        with fit_runtime.speculative_fit_context():
            with fit_runtime.candidate_fit_session(tmp_path / 'speculative'):
                with fit_runtime.cpu_fit_slot():
                    order.append('speculative:enter')
                    speculative_entered.set()
                    assert other_priority_armed.wait(5)
                    deadline = threading.Event()
                    while not deadline.wait(0.05):
                        if fit_runtime.fit_should_yield_for_priority():
                            order.append('speculative:yield')
                            break
                    else:
                        order.append('speculative:timeout')
                order.append('speculative:leave')
                speculative_left.set()

    def run_other_priority():
        speculative_entered.wait(5)
        with fit_runtime.prioritize_fit_workspaces([tmp_path / 'other-final']):
            other_priority_armed.set()
            speculative_left.wait(5)
            with fit_runtime.candidate_fit_session(tmp_path / 'other-final'):
                with fit_runtime.cpu_fit_slot():
                    order.append('final:enter')
                    order.append('final:leave')

    speculative = threading.Thread(target=run_speculative)
    other = threading.Thread(target=run_other_priority)
    speculative.start()
    other.start()
    speculative.join(5)
    other.join(5)
    assert 'speculative:yield' in order
    assert order.index('speculative:leave') < order.index('final:enter')


def test_speculative_fit_waits_while_other_workspace_finalizes(tmp_path, monkeypatch):
    import threading
    from time import sleep
    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 2)
    order = []
    priority_armed = threading.Event()
    final_entered = threading.Event()
    release_final = threading.Event()

    def run_final():
        with fit_runtime.prioritize_fit_workspaces([tmp_path / 'final']):
            priority_armed.set()
            with fit_runtime.candidate_fit_session(tmp_path / 'final'):
                with fit_runtime.cpu_fit_slot():
                    order.append('final:enter')
                    final_entered.set()
                    assert release_final.wait(5)
                    order.append('final:leave')

    def run_speculative():
        assert priority_armed.wait(5)
        acquired = []

        def try_acquire():
            with fit_runtime.speculative_fit_context():
                with fit_runtime.candidate_fit_session(tmp_path / 'speculative'):
                    with fit_runtime.cpu_fit_slot():
                        acquired.append(True)
                        order.append('speculative:enter')

        waiter = threading.Thread(target=try_acquire)
        waiter.start()
        sleep(0.3)
        assert not acquired
        assert final_entered.wait(5)
        release_final.set()
        waiter.join(5)
        assert acquired
        order.append('speculative:after-final')

    final = threading.Thread(target=run_final)
    speculative = threading.Thread(target=run_speculative)
    final.start()
    speculative.start()
    final.join(5)
    speculative.join(5)
    assert order.index('final:enter') < order.index('speculative:enter')
    assert order.index('final:leave') < order.index('speculative:enter')


def test_two_cpu_fit_slots_run_concurrently(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(fit_slots, 'cpu_fit_slot_limit', lambda: 2)
    entered = []
    both_inside = threading.Event()
    release = threading.Event()

    def run_fit(label):
        with fit_runtime.candidate_fit_session(tmp_path / label):
            with fit_runtime.cpu_fit_slot():
                entered.append(label)
                if len(entered) >= 2:
                    both_inside.set()
                assert both_inside.wait(5)
                release.wait(5)

    first = threading.Thread(target=run_fit, args=('a',))
    second = threading.Thread(target=run_fit, args=('b',))
    first.start()
    second.start()
    assert both_inside.wait(5)
    release.set()
    first.join(5)
    second.join(5)
    assert set(entered) == {'a', 'b'}


def test_abandoned_speculative_fit_raises_instead_of_holding_slot(tmp_path):
    fit_runtime.abandon_speculative_workspace(tmp_path / 'speculative')
    with fit_runtime.speculative_fit_context():
        with fit_runtime.candidate_fit_session(tmp_path / 'speculative'):
            try:
                with fit_runtime.cpu_fit_slot():
                    raise AssertionError('abandoned speculative fit must not acquire a slot')
            except fit_runtime.SpeculativePrefetchAbandoned:
                pass


def test_promoted_speculative_fit_keeps_its_own_priority(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    def fit():
        with fit_runtime.speculative_fit_context(), fit_runtime.candidate_fit_session(tmp_path):
            assert not fit_runtime.fit_should_yield_for_priority()
            with fit_runtime.cpu_fit_slot(timeout_seconds=0.5):
                return 'prepared'

    with fit_runtime.prioritize_fit_workspaces([tmp_path]), ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(fit).result(timeout=2) == 'prepared'


def test_nested_fit_priority_preserves_owner_and_explicit_cancellation(tmp_path):
    with fit_runtime.speculative_workspace(tmp_path):
        with fit_runtime.speculative_fit_context(), fit_runtime.candidate_fit_session(tmp_path):
            with fit_runtime.prioritize_fit_workspaces([tmp_path]):
                with fit_runtime.prioritize_fit_workspaces([tmp_path]):
                    assert not fit_runtime.fit_should_yield_for_priority()
                assert fit_runtime._PRIORITY_WORKSPACES[str(tmp_path.resolve())] == 1
                fit_runtime.abandon_speculative_workspace(tmp_path)
                assert fit_runtime.fit_should_yield_for_priority()
    assert str(tmp_path.resolve()) not in fit_runtime._PRIORITY_WORKSPACES


def test_browser_fit_cancellation_is_owned_by_task_not_workspace(tmp_path):
    import pytest
    from exercise_motion_pkg.browser_workers import BrowserWorkers

    workers = BrowserWorkers(workers=1)

    def fit():
        with fit_runtime.candidate_fit_session(tmp_path):
            with fit_runtime.cpu_fit_slot():
                assert not fit_runtime.fit_should_yield_for_priority()
                return 'finalized'

    try:
        # Prefetch is still active when finalization submits work for the same
        # workspace. Reuse the browser thread to also check context isolation.
        with fit_runtime.speculative_workspace(tmp_path):
            fit_runtime.abandon_speculative_workspace(tmp_path)
            with fit_runtime.speculative_fit_context():
                with pytest.raises(fit_runtime.SpeculativePrefetchAbandoned):
                    workers.run(fit)
            with fit_runtime.prioritize_fit_workspaces([tmp_path]):
                assert workers.run(fit) == 'finalized'
    finally:
        workers.close()


def test_browser_worker_inherits_finalization_priority_exemption(tmp_path, monkeypatch):
    """Nested worker fits must inherit the priority context even if their
    workspace key differs from the outer finalization's candidate list."""
    from exercise_motion_pkg.browser_workers import BrowserWorkers

    workers = BrowserWorkers(workers=1)
    monkeypatch.setattr(fit_slots, 'PRIORITY_BLOCK_GRACE_SECONDS', 0.1)
    try:
        with fit_runtime.prioritize_fit_workspaces([tmp_path / 'prioritized']):
            def fit():
                with fit_runtime.candidate_fit_session(tmp_path / 'nested-workspace'):
                    with fit_runtime.cpu_fit_slot() as waited:
                        return waited

            assert workers.run(fit) < 0.5
    finally:
        workers.close()


def test_abandoned_speculative_workspace_yields_without_priority(tmp_path):
    import threading
    order = []
    speculative_entered = threading.Event()
    abandon_armed = threading.Event()
    speculative_left = threading.Event()

    def run_speculative():
        with fit_runtime.speculative_fit_context():
            with fit_runtime.candidate_fit_session(tmp_path / 'speculative'):
                with fit_runtime.cpu_fit_slot():
                    order.append('speculative:enter')
                    speculative_entered.set()
                    assert abandon_armed.wait(5)
                    while not fit_runtime.fit_should_yield_for_priority():
                        threading.Event().wait(0.05)
                    order.append('speculative:yield')
                order.append('speculative:leave')
                speculative_left.set()

    def run_abandon():
        speculative_entered.wait(5)
        fit_runtime.abandon_speculative_workspace(tmp_path / 'speculative')
        abandon_armed.set()
        speculative_left.wait(5)
        with fit_runtime.candidate_fit_session(tmp_path / 'speculative'):
            with fit_runtime.cpu_fit_slot():
                order.append('final:enter')
                order.append('final:leave')

    speculative = threading.Thread(target=run_speculative)
    abandon = threading.Thread(target=run_abandon)
    speculative.start()
    abandon.start()
    speculative.join(5)
    abandon.join(5)
    assert order.index('speculative:yield') < order.index('speculative:leave')
    assert order.index('speculative:leave') < order.index('final:enter')


def test_final_fit_does_not_self_preempt_when_only_own_workspace_prioritized(tmp_path):
    import threading
    entered = threading.Event()
    release = threading.Event()
    order = []

    def run_final():
        with fit_runtime.prioritize_fit_workspaces([tmp_path / 'final']):
            with fit_runtime.candidate_fit_session(tmp_path / 'final'):
                with fit_runtime.cpu_fit_slot():
                    order.append('final:enter')
                    entered.set()
                    assert not fit_runtime.fit_should_yield_for_priority()
                    release.wait(5)
                    order.append('final:leave')

    thread = threading.Thread(target=run_final)
    thread.start()
    assert entered.wait(5)
    release.set()
    thread.join(5)
    assert order == ['final:enter', 'final:leave']


def test_cpu_queue_wait_preserves_remaining_candidate_budget(monkeypatch):
    from contextlib import contextmanager
    now = [0.]
    monkeypatch.setattr(fit_runtime, 'monotonic', lambda: now[0])
    monkeypatch.setattr(motion, "MIN_USEFUL_FIT_SECONDS", 0.)

    @contextmanager
    def delayed_slot(*, timeout_seconds=None):
        assert timeout_seconds is None
        now[0] += 20.
        # Match production: queue wait does not consume candidate budget.
        session = fit_runtime.current_fit_session()
        if session is not None and session.started is not None:
            session.started += 20.
        yield 20.

    monkeypatch.setattr(fit_slots, 'cpu_fit_slot', delayed_slot)
    received = []
    def fit(payload, **kwargs):
        received.append(kwargs['timeout_seconds'])
        return payload, {'applied': False, 'reason': 'fit_timeout'}
    monkeypatch.setattr(motion, '_fit_observed_cycles', fit)
    with fit_runtime.candidate_fit_session(budget_seconds=10.) as session:
        assert session.remaining() == pytest.approx(10., abs=1e-4)
        now[0] += 3.
        _, report = motion.fit_controlled_motion({'frames': []})
        # Work before the fit starts is not charged to the fit budget; only the
        # fit itself (and queue wait, which is rebased) is charged.
        assert session.remaining() == pytest.approx(10., abs=1e-4)
    assert received == [pytest.approx(10., abs=1e-4)]
    assert report['cpuFitQueueWaitSeconds'] == 20.


def test_fit_fails_within_budget_when_local_cpu_fit_lanes_remain_occupied(monkeypatch):
    monkeypatch.setattr(fit_slots, "cpu_fit_slot_limit", lambda: 1)
    monkeypatch.setattr(fit_slots, "_FIT_IN_USE", 1)
    monkeypatch.setattr(
        motion,
        "_fit_candidate_motion",
        lambda *_args, **_kwargs: pytest.fail("Fit must not start without a CPU slot"),
    )

    _, report = motion.fit_controlled_motion({"frames": []}, timeout_seconds=0.05)

    assert report["applied"] is False
    assert report["reason"] == "fit_timeout"
    assert report["failureStage"] == "cpu_fit_slot_admission"
    assert 0.0 <= report["cpuFitQueueWaitSeconds"] < 0.5


def test_anatomy_resume_reuses_completed_frames_and_invalidates_changed_input(tmp_path, monkeypatch):
    fixture = json.loads((Path(__file__).parent/'fixtures/sequence_stabilization_stance.json').read_text())
    names = list(fixture['joints'])
    points = np.tile(np.array(list(fixture['joints'].values())), (3, 1, 1))
    rig = motion.FixedRig(points, names)
    points = rig.decode(rig.initial)
    axis = points[0, names.index('neck')]-points[0, names.index('pelvis')]
    lateral = points[0, names.index('right_hip')]-points[0, names.index('left_hip')]
    forward = np.cross(axis, lateral)
    points[:, names.index('spine1')] += forward/np.linalg.norm(forward)*.14
    with fit_runtime.candidate_fit_session(tmp_path):
        expected, report = anatomy.repair_rig_anatomy(motion.FixedRig(points, names), points, deadline=monotonic()+10.)
    assert report['passed']
    assert (tmp_path/'anatomy_repair_checkpoint.json').exists()
    original_solver = anatomy.least_squares
    calls = []

    def solve(*args, **kwargs):
        calls.append(True)
        return original_solver(*args, **kwargs)

    monkeypatch.setattr(anatomy, 'least_squares', solve)
    with fit_runtime.candidate_fit_session(tmp_path) as session:
        actual, report = anatomy.repair_rig_anatomy(motion.FixedRig(points, names), points, deadline=monotonic()+10.)
        assert session.reused_frames == 3
    assert not calls
    np.testing.assert_array_equal(actual, expected)
    from exercise_motion_pkg import physical_validation
    original_spans = physical_validation.span_rigidity_violations
    def changed_span_targets(values, joint_names, span_targets=None):
        result = original_spans(values, joint_names, span_targets)
        if span_targets is None:
            return {label: (deviation, target * 1.001) for label, (deviation, target) in result.items()}
        return result
    with monkeypatch.context() as context:
        context.setattr(physical_validation, 'span_rigidity_violations', changed_span_targets)
        with fit_runtime.candidate_fit_session(tmp_path) as session:
            _, changed_report = anatomy.repair_rig_anatomy(
                motion.FixedRig(points, names), points, deadline=monotonic()+10.)
            assert session.reused_frames == 2  # Only the two duplicate frames reuse the newly solved constraint.
            assert changed_report['passed']
        assert calls  # Same frame and rig, different clip constraint must be solved again.
    calls.clear()
    altered = points.copy()
    altered[:, names.index('spine1')] += forward/np.linalg.norm(forward)*.005
    with fit_runtime.candidate_fit_session(tmp_path):
        anatomy.repair_rig_anatomy(motion.FixedRig(altered, names), altered, deadline=monotonic()+10.)
    assert calls


def test_timed_out_fit_resumes_trajectory_in_a_later_session(tmp_path, monkeypatch):
    from test_controlled_motion_pipeline import accepted_payload
    payload = accepted_payload()
    payload.pop('fixedRig')
    payload.pop('controlledMotionFit')
    for index, frame in enumerate(payload['frames']):
        frame['joints']['head'][0] += .002*(-1)**index
    solver = motion.solve_trajectory
    first_call = [True]

    def interrupt_after_progress(residual, initial, pattern, max_evaluations, **kwargs):
        solved = solver(residual, initial, pattern, max_evaluations, **kwargs)
        if first_call[0]:
            first_call[0] = False
            residual(solved.x)
            raise TimeoutError('Deadline after completed solver work')
        return solved

    monkeypatch.setattr(motion, 'solve_trajectory', interrupt_after_progress)
    real_fit = motion._fit_controlled_motion

    def keep_timeout_incomplete(payload, **kwargs):
        # A timed-out iterate may already pass independent validation. Keep the
        # incomplete-processing resume path covered even when that happens.
        result, report = real_fit(payload, **kwargs)
        if (report.get('optimizerTermination') in {'time_budget', 'solve_phase_budget'}
                and report.get('applied')):
            return payload, {**report, 'applied': False, 'reason': 'fit_timeout'}
        return result, report

    monkeypatch.setattr(motion, '_fit_controlled_motion', keep_timeout_incomplete)
    with fit_runtime.candidate_fit_session(tmp_path):
        _, first = motion.fit_controlled_motion(payload, max_evaluations=2, timeout_seconds=60.)
    assert motion.controlled_fit_processing_incomplete(first), first
    with fit_runtime.candidate_fit_session(tmp_path) as session:
        assert session.trajectories
        _, second = motion.fit_controlled_motion(payload, max_evaluations=2, timeout_seconds=60.)
    assert second.get('resumedTrajectory'), second


def test_iteration_limit_is_processing_incomplete_without_overriding_acceptance():
    assert motion.controlled_fit_processing_incomplete({'reason': 'fit_evaluation_limit', 'applied': False})
    assert not motion.controlled_fit_processing_incomplete({'reason': 'validated_controlled_motion', 'applied': True})


def test_evaluation_limit_skips_continuation_when_acceptance_stalled(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from test_controlled_motion_pipeline import accepted_payload

    payload = accepted_payload()
    payload.pop('fixedRig', None)
    payload.pop('controlledMotionFit', None)
    for index, frame in enumerate(payload['frames']):
        frame['joints']['head'][0] += .05 * (-1) ** index
        frame['joints']['pelvis'][1] += .02
    eval_sizes = []

    def force_eval_limit(residual, initial, pattern, max_evaluations, **kwargs):
        # Skip the real LS work: return a corrupted iterate that fails checks
        # with optimizer status=0 so the fit_evaluation_limit path owns the report.
        eval_sizes.append(max_evaluations)
        x = np.asarray(initial, dtype=float).copy()
        x = x + (0.15 if max_evaluations >= 25 else 0.02)
        return SimpleNamespace(x=x, nfev=max_evaluations, status=0)

    monkeypatch.setattr(motion, 'solve_trajectory', force_eval_limit)
    with fit_runtime.candidate_fit_session(tmp_path):
        _, report = motion._fit_controlled_motion(payload, timeout_seconds=180.)
    assert not report.get('applied')
    assert report.get('reason') == 'fit_validation_failed', report
    assert not report.get('evaluationContinuation'), report
    assert (report.get('boundedRefinement') or {}).get('stopReason') in {
        'acceptance_stalled', 'objective_stalled'}, report
    assert report.get('termination') in motion.EVIDENCE_TERMINATIONS, report
    assert not motion.controlled_fit_processing_incomplete(report), report
    # Main solve chunk (up to 25 when budget permits) plus short refinement
    # blocks; no full continuation.
    assert eval_sizes and all(size <= 25 for size in eval_sizes), eval_sizes
    assert eval_sizes.count(5) >= 1, eval_sizes
    assert len(eval_sizes) <= 1 + 2 + 3, eval_sizes  # chunks + polish


def test_acceptance_stalled_helpers_match_prod_timeout_signatures():
    assert motion.acceptance_stalled_after_refinement({
        'blocks': [
            {'failedChecks': ['jointRange']},
            {'failedChecks': ['jointRange']},
        ]})
    assert not motion.acceptance_stalled_after_refinement({
        'blocks': [
            {'failedChecks': ['jointRange', 'settling']},
            {'failedChecks': ['jointRange']},
        ]})
    assert motion.refinement_improved_acceptance({
        'initialFailedChecks': ['jointRange', 'settling'],
        'blocks': [{'failedChecks': ['jointRange']}],
    })
    assert not motion.refinement_improved_acceptance({
        'initialFailedChecks': ['jointRange'],
        'blocks': [{'failedChecks': ['jointRange']}],
    })


def test_progressive_fit_yields_only_a_scored_trajectory_and_revalidates(tmp_path, monkeypatch):
    from test_controlled_motion_pipeline import accepted_payload
    from exercise_motion_pkg.bake_and_rank import _defer_resumable_fit
    payload = accepted_payload()
    payload.pop('fixedRig')
    payload.pop('controlledMotionFit')
    for index, frame in enumerate(payload['frames']):
        frame['joints']['head'][0] += .002*(-1)**index
    # Shorten just the voluntary first slice, leaving the true caller limit intact.
    original = motion.fit_time_budget
    monkeypatch.setattr(motion, 'fit_time_budget', lambda payload, timeout_seconds=None:
                        0. if timeout_seconds is None else original(payload, timeout_seconds))
    with fit_runtime.progressive_fit_pass(0) as progress, fit_runtime.candidate_fit_session(tmp_path) as first:
        _, report = motion.fit_controlled_motion(payload, max_evaluations=3, timeout_seconds=180.)
        assert report.get('progressiveSliceEnded') and not report['applied'], report.get('reason')
        assert _defer_resumable_fit(report)
        assert progress.next_stage == 1
        assert first.trajectories and first.previously_spent > 0.
    with fit_runtime.progressive_fit_pass(1), fit_runtime.candidate_fit_session(tmp_path) as second:
        assert second.previously_spent == first.previously_spent
        _, resumed = motion.fit_controlled_motion(payload, max_evaluations=3, timeout_seconds=180.)
        assert resumed.get('resumedTrajectory') and resumed.get('checks')
        assert not resumed.get('progressiveSliceEnded')
        assert second.previously_spent > first.previously_spent


def test_progressive_fit_rescue_requires_retained_acceptance_progress():
    report = dict(applied=False, reason='fit_evaluation_limit', trajectoryCheckpointUpdated=True)
    assert not motion._progressive_fit_resume(report, 1, 120.)
    report['evaluationContinuation'] = dict(retained=True, acceptanceProgress=dict(improved=True))
    assert motion._progressive_fit_resume(report, 1, 120.)
    assert not motion._progressive_fit_resume(report, 1, 1.)
    assert not motion._progressive_fit_resume(report, 2, 120.)
    report['evaluationContinuation']['retained'] = False
    report['boundedRefinement'] = dict(blocks=[dict(acceptanceProgress=dict(improved=True))])
    assert not motion._progressive_fit_resume(report, 1, 120.)
    assert not motion._progressive_fit_resume(report, 0, 120.)


def test_progressive_fit_runs_on_owner_and_leaves_browser_available(tmp_path, monkeypatch):
    from threading import get_ident
    from exercise_motion_pkg import bake_and_rank as bake
    from exercise_motion_pkg import browser_workers
    owner = get_ident()
    workers = browser_workers.BrowserWorkers(workers=1)
    monkeypatch.setattr(browser_workers, '_workers', workers)

    class StopBeforeRender(Exception):
        pass

    def before_render(*args, **kwargs):
        assert get_ident() == owner
        assert workers.run(get_ident) != owner
        assert workers.run(fit_runtime.current_fit_pass) is fit_runtime.current_fit_pass()
        assert bake._defer_resumable_fit(dict(applied=False, progressiveFitResume='resume_incomplete_trajectory'))
        raise StopBeforeRender

    monkeypatch.setattr(bake, 'load_verified_source_pose_reference', before_render)
    try:
        with fit_runtime.progressive_fit_pass(0) as progress, pytest.raises(StopBeforeRender):
            bake._bake_preview_loops_with_playwright_uncached(tmp_path/'preview.html', [], tmp_path, 3)
        assert progress.next_stage == 1
        assert workers.run(fit_runtime.current_fit_pass) is None
    finally:
        workers.close()
