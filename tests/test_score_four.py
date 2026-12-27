"""Release decisions depend on diagnosis judgments as well as row-level detection."""
import json
from pathlib import Path

import pytest


@pytest.fixture
def scorer(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'benchmarks/exercise_generalization'))
    import score_four

    before = [dict(id='x', status='REVIEW', reasons=['First explanation'])]
    labels = {'x': dict(name='Movement', verdict='issue', reason='Ground truth')}
    reference = ([dict(id='x')], labels, set(), before, {'x': 'matched'})
    monkeypatch.setattr(score_four, 'references', lambda: [('sample', reference)])
    (tmp_path / 'sample.json').write_text(json.dumps(before))
    return score_four


def test_changed_reasons_require_bound_judgment_and_can_block_release(scorer, tmp_path):
    assert scorer.score(tmp_path, [])['release']['passed']
    candidate = [dict(id='x', status='REVIEW', reasons=['Different explanation'])]
    (tmp_path / 'sample.json').write_text(json.dumps(candidate))
    with pytest.raises(ValueError, match='diagnoses required'):
        scorer.score(tmp_path, [])
    review, = scorer.score(tmp_path, [], pending_only=True)
    review.update(match='unrelated', note='Wrong joint')
    result = scorer.score(tmp_path, [review])
    assert result['aggregate']['candidate']['precision'] == 1
    assert not result['release']['passed']
    assert {'matched', 'diagnosisAccuracy'} <= {r['metric'] for r in result['release']['regressions']}
    with pytest.raises(ValueError, match='Invalid diagnosis'):
        scorer.score(tmp_path, [dict(review, reasons=['Stale claim'])])


def test_cohort_regression_cannot_be_cancelled_by_a_gain_elsewhere(scorer, tmp_path):
    baseline = scorer.score(tmp_path, [])['sample']['baseline']
    lower = dict(baseline, precision=None, recall=0)
    result = scorer.release(dict(a=dict(baseline=baseline, candidate=lower),
                                 b=dict(baseline=lower, candidate=baseline)))
    assert not result['passed']
    assert {(r['group'], r['metric']) for r in result['regressions']} == {('a', 'precision'), ('a', 'recall')}
