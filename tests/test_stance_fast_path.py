"""Regression cases for fast stance proposals and the shared source clock."""
import numpy as np

from exercise_motion_pkg import controlled_motion as motion
from exercise_motion_pkg.contact_constraints import _PatchTimeIndex, _same_source_time


def test_rejected_proposal_restarts_from_source_with_only_remaining_budget(monkeypatch):
    calls = []
    source = {'frames': []}

    def solve(payload, *, timeout_seconds, allow_stance_seed=True, **kwargs):
        assert payload is source
        calls.append((timeout_seconds, allow_stance_seed))
        if allow_stance_seed:
            return {'invalid': True}, {'applied': False, '_retryWithoutStanceSeed': {
                'failedChecks': ['contacts']}}
        return payload, {'applied': False, 'reason': 'normal_solver_rejected'}

    monkeypatch.setattr(motion, '_fit_controlled_motion_impl', solve)
    ticks = iter([1., 4., 7.])
    monkeypatch.setattr(motion, 'monotonic', lambda: next(ticks))
    result, report = motion._fit_controlled_motion(source, timeout_seconds=30.)
    assert calls == [(30., True), (27., False)]
    assert result is source and not report['applied']
    assert report['reason'] == 'normal_solver_rejected'
    assert report['rejectedStanceSeed']['failedChecks'] == ['contacts']


def test_patch_clock_retains_duplicate_matches_and_ignores_invalid_times():
    times = [1., None, 0., 1.0000002, '0', np.nan, np.inf, 'missing', 0.000001]
    index = _PatchTimeIndex({'footPatchEvidence': {'sourceTimesSec': times}})
    for query in [0., 1., 2., '0', None, np.nan, np.inf]:
        assert index.matching(times, query) == [
            i for i, t in enumerate(times) if _same_source_time(t, query)]
