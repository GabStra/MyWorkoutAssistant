"""Score directly observed cue contacts before any gate or independent verification."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent
labels = json.loads((root/'contact_labels.json').read_text())
kinds = set('hands_suspended feet_suspended flat_surface back_upright legs_secured external_hand_brace both_hands_gripping'.split())
assert len(labels) == 80 and all(set(x) <= kinds for x in labels.values())


def score(file):
    rows = json.loads(file.read_text())['readings']
    assert list(rows)[::5] == list(labels) or set(list(rows)[::5]) == set(labels)
    counts = {k:Counter() for k in sorted(kinds)}
    exact = 0
    for key, expected in labels.items():
        seen = {c for e in rows[key]['events'] for c in e['contacts']} & kinds
        exact += seen == set(expected)
        for k in kinds:
            counts[k]['tp' if k in expected and k in seen else 'fn' if k in expected else
                      'fp' if k in seen else 'tn'] += 1
    return dict(exact=exact, totals=sum(counts.values(),Counter()), contacts=counts)


result = {name:score(path/'geometry.json') for name,path in [
    ('previous',root.parent/'spatial_replay_20261228'),('roles',root/'roles')]}
(root/'contact_accuracy.json').write_text(json.dumps(result,indent=2)+'\n')
for name,v in result.items():
    print(name,v['exact'], v['totals'],v['contacts'])
