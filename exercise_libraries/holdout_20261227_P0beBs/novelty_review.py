"""Inspect a blind comparison by combined reference index, with no access to decisions."""
import json
from pathlib import Path
import sys
root = Path(__file__).parent
def read(name):
    assert name in ("blind", "combined")
    return json.loads((root / (name + '.json')).read_bytes())
def print_rows(rows, indices, detail=False):
    for i in indices:
        r = rows[i-1]
        print(i, r['name'], ', '.join(r['accessories']), end=' ')
        if detail: print('|', r.get('setupCue'), '|', r.get('executionCue'), end='')
        print()
def validate(fresh, prior, labels):
    assert [r['n'] for r in labels] == [r['n'] for r in fresh] == list(range(1, len(fresh)+1))
    for label in labels:
        assert label['status'] in {'new','repeat','uncertain'} and label['reason']
        assert label['ref'] is None if label['status'] == 'new' else label['ref'] is not None or label['status'] == 'uncertain'
        if label['ref'] is not None: assert 1 <= label['ref'] <= len(prior)
if __name__ == '__main__':
    rows = read(sys.argv[1])
    ix = [int(i) for i in sys.argv[2:]]
    print_rows(rows, ix or range(1,len(rows)+1), bool(ix))
