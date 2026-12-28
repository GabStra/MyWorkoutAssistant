"""Paired counts against the previous production comparison, including veto regressions."""
from pathlib import Path
import json

root = Path(__file__).parent
def read(name):
    return json.loads((root / (name + '.json')).read_text())

def counts(name):
    old, new = (read(prefix + name + '-results') for prefix in ('previous-', ''))
    assert old['baseline'].keys() == new['baseline'].keys()
    def flag(report, key, metric):
        return bool(report['baseline'][key][metric] or report['structured'][key][metric])
    rows = {}
    for metric in ('detected', 'transferred', 'falseVeto'):
        before, after = [{k for k in r['baseline'] if flag(r,k,metric)} for r in (old,new)]
        rows[metric] = dict(before=len(before), after=len(after), gained=sorted(after-before), lost=sorted(before-after))
    return rows

if __name__ == '__main__':
    report = {name: counts(name) for name in ('historical', 'prior', 'blind', 'unseen', 'new', 'heldout', 'confirmation', 'freshset', 'validation', 'working', 'properties', 'spatial', 'states')}
    print(json.dumps(report, indent=2))
