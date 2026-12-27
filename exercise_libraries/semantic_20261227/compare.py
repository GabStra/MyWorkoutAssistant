"""Summarize paired cue retrieval, contrast errors and the two post-change wording checks."""
from pathlib import Path
import json

root = Path(__file__).parent
suite = root.parent / 'consistency_20261227'
def read(p):
    return json.loads(p.read_bytes())

summary = {}
for path in sorted((suite/'models').glob('*.json')):
    result = read(path)
    if 'ab' not in result:
        continue
    groups = [result[k] for k in ('ab', 'c')]
    assert [g['queries'] for g in groups] == [48, 24]
    summary[path.stem] = {k: sum(g[k] for g in groups) for k in groups[0] if k != 'records'}
print('model / embedding hits / hybrid hits / embedding errors / hybrid errors')
for name, scores in summary.items():
    print(name, *(scores[k] for k in ('embeddingHits','hybridHits','preferredAltered','hybridPreferredAltered')))
for variant in ('d', 'e'):
    prior = read(suite/'resolved'/f'{variant}.json')
    current = read(suite/'integrated'/f'{variant}.json')
    assert len(prior)==len(current)==24
    assert [r['inputHash'] for r in prior] == [r['inputHash'] for r in current]
    summary[variant] = {}
    for name, rows in [('before',prior),('after',current)]:
        summary[variant][name] = [r['name'] for r in rows if (r['catalogue']['status']=='PASS') != (r['expected']=='ok')]
    print(variant, summary[variant])
(root/'models.json').write_text(json.dumps(summary,indent=2)+'\n')
