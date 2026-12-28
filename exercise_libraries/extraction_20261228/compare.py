"""Summarize paired live captures without rerunning the providers."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent
prior = root.parent/'spatial_replay_20261228'


def read(path):
    return json.loads(path.read_text())


def changes(before, after):
    changes = []
    for a,b in zip(read(before), read(after), strict=True):
        assert all(a[k] == b[k] for k in ('n','inputOrdinal','name','verdict','category'))
        if a['decision'] != b['decision']:
            changes.append(dict(n=a['n'], name=a['name'], verdict=a['verdict'], category=a['category'],
                                before=a['decision'], after=b['decision'], reasons=a['held'] or b['held']))
    return changes


def transfer(path):
    return Counter(f"{x['expected']} to {x['observed']}" for x in read(path)['results'])


def contacts(path):
    readings = read(path)['readings']
    return Counter(c for v in readings.values() for c in set(c for e in v['events'] for c in e['contacts']))


summary = dict(fixed=changes(prior/'fresh_cases.json', root/'fixed_cases.json'),
               fresh=changes(root/'control_cases.json',root/'fresh_cases.json'),
               contactCounts=[contacts(path/'geometry.json') for path in (prior,root/'roles')],
               newTransfer=[transfer(root/f/'extraction_transfer.results.json') for f in ('baseline','roles')],
               previousTransfer=[transfer(prior/'final_transfer.json'),transfer(root/'roles/spatial_holdout.results.json')])
(root/'changes.json').write_text(json.dumps(summary, indent=2)+'\n')
for pair in ('fixed','fresh'):
    print(pair,Counter((x['verdict'],x['before'],x['after']) for x in summary[pair]))
print(summary['newTransfer'],summary['previousTransfer'])
