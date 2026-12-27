"""Offline by default. Pass a local port to populate missing independent readings."""
import sys
from time import monotonic

from exercise_library_generator_pkg import focused_transitions as focus
from transition_benchmark import ROOT, MODEL, PRIOR, digest, groups, read, references, save, tr
from score_transitions import compare_rows, paired

OUT = ROOT / 'focused_20261227'


def reader(module, port):
    cache = OUT / 'cache'
    cache.mkdir(parents=True, exist_ok=True)

    def decode(kind, text):
        key = digest(['b13735', MODEL, tr.grammar(module.PHASES), module.PROMPTS[kind], kind, text])
        path = cache / key
        if not path.exists() and port:
            raw = module.request(port, kind, text)
            path.write_text(raw)
        return path.read_text()
    return decode


def run(port=None, only=()):
    start = monotonic()
    cohorts = dict(references())
    scores = {}
    inputs = dict(groups())
    if (OUT / 'blind.json').exists():
        inputs['unseen'] = [r[k] for r in read(OUT / 'blind.json') for k in ('valid', 'invalid')]
    for name in ['internal','blind',*cohorts,'source',*'abcdef','unseen']:
        if name not in inputs or (only and name not in only):
            continue
        rows = inputs[name]
        ids = range(len(rows))
        if name in cohorts:
            definitions, labels, *_ = cohorts[name]
            previous = read(PRIOR / (name + '.json'))
            ids = [r['id'] for r in definitions]
            expected = [labels[i]['verdict'] for i in ids]
        elif name not in ('internal','blind','unseen'):
            labels = read(PRIOR / 'final' / (name + '.json'))
            assert [r['n'] for r in labels] == [r['n'] for r in rows]
            previous = [r['catalogue'] for r in labels]
            ids = [r['id'] for r in previous]
            expected = [r['expected'] for r in labels]
        records = [dict(id=i, planningProfile=dict(inferred=row)) for i,row in zip(ids,rows,strict=True)]
        for module in ((tr,focus) if name=='unseen' else (focus,)):
            key = name if module is focus else 'unseen-control'
            result = module.audit(records, reader(module, port), workers=12)
            score = (paired(key,result) if name in ('internal','blind','unseen')
                     else compare_rows(result,previous,expected))
            scores[key] = score
            save(OUT / (key+'-report.json'), result)
            print(key, score.get('counts',score), round(monotonic()-start,1), flush=True)
    if not only:
        save(OUT / 'scores.json', scores)


if __name__ == '__main__':
    run(int(sys.argv[1]) if len(sys.argv)>1 else None, sys.argv[2:])
