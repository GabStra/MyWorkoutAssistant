"""Verify same-candidate receipts and recompute scores without making model calls."""
import json
from collections import Counter
from pathlib import Path

root = Path(__file__).parent


def read(name):
    return json.loads((root / (name + '.json')).read_text())


base = read('../resume/library.coverage')
audit = read('../blind_audit')['byId']
original = read('../resume/midcheck')['exerciseDefinitions']
solver = read('../solver_blind')
labels = {r['n']: r for r in read('../solver_labels')}
cues = {r['key']: r for r in read('../resume/blind_cues')}
for key, plan in base['physicalPlans'].items():
    if key in cues:
        continue
    text = plan['cues']
    match, = [r for r in solver if (r['name'], r['setup'], r['execution']) ==
              (plan['candidate']['name'], text['setupCue'], text['executionCue'])]
    cues[key] = match
    audit[key] = labels[match['n']]

for stage, name in [('before', 'control'), ('after', 'revised')]:
    plans = read(stage)
    decisions = read(name + '_decisions')
    assert set(decisions['publicationDecisions']) == set(base['publicationDecisions'])
    profiles = {r['id']: r for r in plans['library']['exerciseDefinitions']}
    assert profiles.keys() == base['physicalPlans'].keys()
    passed = Counter()
    for row in original:
        k = row['id']
        if decisions['publicationDecisions'][k] != 'PASS':
            continue
        active = profiles.get(k, row)
        for field in ('name', 'equipmentId', 'requiredAccessoryEquipmentIds'):
            assert active.get(field) == row.get(field)
        facts = active['planningProfile']['inferred']
        assert (facts['setupCue'], facts['executionCue']) == (cues[k]['setup'], cues[k]['execution'])
        assert k in decisions['spatialReadings']
        passed[audit[k]['verdict']] += 1
    summary = read(name + '_summary')
    assert passed == summary['after']['PASS']
    drafts = read(stage + '_drafts')['stats']
    assert drafts['errors'] == 0 and drafts['rows'] == len(profiles)
    stages = [drafts, plans['stats'], summary]
    print(stage, passed, sum(s['calls'] for s in stages), round(sum(s['seconds'] for s in stages), 2))
for trial in read('stability'):
    print('Title flags', Counter(audit[k]['verdict'] for k in trial['gaps']))
