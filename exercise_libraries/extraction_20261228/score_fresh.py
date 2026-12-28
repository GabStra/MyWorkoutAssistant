"""Blind fresh-generation scoring. Match equipment and literal cues before joining labels."""
from collections import Counter
import json
from pathlib import Path

root = Path(__file__).resolve().parent

def read(name):
    return json.loads((root/name).read_text())

gear = {x['id']:x['name'] for group in ('equipments','accessoryEquipments') for x in read(
    '../full_inventory_20261227/equipment.json')[group]}
coverage = read('resume/library.coverage.json')
published = read('resume/library.json')['exerciseDefinitions']
assert {x['id'] for x in published} == {k for k,v in coverage['publicationDecisions'].items() if v=='PASS'}
source = {r['key']:r for r in read('resume/blind_cues.json')}
labels = {r['n']:r for r in read('solver_labels.json')}
old = read('baseline/solver_readings.json')['readings']
new = coverage['spatialReadings']
kinds = set('hands_suspended feet_suspended flat_surface back_upright legs_secured external_hand_brace both_hands_gripping'.split())
assert set(labels)==set(range(1,104))
result = {label: Counter() for label in ('previous','revised')}
cases = []
for r in read('solver_blind.json'):
    n = r['n']
    expected = labels[n]
    matches = [k for k,entry in coverage['physicalPlans'].items() if entry['candidate']['name']==r['name']
               and entry['cues']['setupCue']==r['setup'] and entry['cues']['executionCue']==r['execution']
               and [gear[i] for i in [entry['candidate'].get('equipmentId'),*entry['candidate']['requiredAccessoryEquipmentIds']]
                    if i] == r['gear']]
    assert len(matches)<=1
    key = matches[0] if matches else None
    status = coverage['publicationDecisions'].get(key, 'earlier exclusion')
    record = dict(n=n,name=r['name'],decision=status,verdict=expected['verdict'],reason=expected['reason'],
                  held=coverage['publicationHolds'].get(key,[]),matched=False)
    cases.append(record)
    if key not in new or str(n) not in old:
        continue
    assert source[key]['setup']==r['setup'] and source[key]['execution']==r['execution']
    record['matched']=True
    truth=set(expected['contacts'])
    assert truth<=kinds
    for label,reading in [('previous',old[str(n)]),('revised',new[key])]:
        contacts={c for event in reading['events'] for c in event['contacts']} & kinds
        result[label].update(exact=int(truth==contacts),tp=len(truth & contacts),
                             fp=len(contacts-truth),fn=len(truth-contacts))
        record[label]=dict(extra=sorted(contacts-truth),absent=sorted(truth-contacts))
summary=dict(publication=Counter(coverage['publicationDecisions'].values()),published=len(published),
             spatialReadings=len(new),spatialChecks=len(coverage['spatialChecks']),
             blindByDecision={k:Counter(x['verdict'] for x in cases if x['decision']==k)
                              for k in sorted({x['decision'] for x in cases})},
             matched=sum(x['matched'] for x in cases),contacts=result)
(root/'generation_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
(root/'generation_cases.json').write_text(json.dumps(cases,indent=2)+'\n')
print(json.dumps(summary,indent=2))
