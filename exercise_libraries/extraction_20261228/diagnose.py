"""Diagnostic-only counterfactuals on held and passed rows, without changing production."""
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch
from physical_publication import BASE, read, g, movement_cycle as cycle

root = Path(__file__).resolve().parent
rows = read(BASE/'broader/library.json')['exerciseDefinitions']
items = g._all_equipment_items(read(BASE/'equipment.json'))
plans = {k:v for folder in (BASE,BASE/'broader') for k,v in read(folder/'library.coverage.json')['movementPlans'].items()}
identities = read(root.parent/'identity_replay_20261228/identities.json')['readings']
strokes = cycle.strokes


def include_steps(steps):
    return [dict(s, action='locomotor') if s['action'] in ('step','jump','cycle') else s for s in strokes(steps)]


def replay(label, folder):
    cases = read(root/(label+'_cases.json'))
    by_n = {x['n']:x for x in cases}
    pairs = Counter()
    leakage = []
    traces = read(folder/'verified_traces.json')['traces']
    changes = []
    for x in cases:
        if x['category']=='duplicate':
            peer = by_n[x['duplicateOf']]
            count = sum(r['decision']=='PASS' for r in (x,peer))
            pairs[count]+=1
            if count==2:
                leakage.append([x['n'], peer['n']])
        if x['decision']!='PASS':
            continue
        r = rows[x['inputOrdinal']-1]
        k=r['id']
        trace=traces.get(k)
        if not trace:
            continue
        plan=plans[k]
        alerts=[]
        if any('BENCH' in items[a].get('capabilities',[]) for a in r['requiredAccessoryEquipmentIds']):
            if (plan['equipment'].get('bearing')=='floor' and identities.get(k,{}).get('support')=='floor'
                    and trace['contacts'] and all(t.endswith('_floor') for t in trace['contacts'])):
                alerts.append('required bench with only floor contact')
        movement = plan['movement']
        if (movement.get('joint'),movement.get('motion'),movement.get('pattern'),movement.get('target')) == (
                'scapula','protract','isolation','chest'):
            alerts.append('lossy target mapping')
        with patch.object(cycle, 'strokes', include_steps):
            test=cycle.check(plan,trace,items.get(r.get('equipmentId'),{}).get('type'))
        for key in ('missing','review','conflicts'):
            alerts.extend(test[key])
        if alerts:
            changes.append(dict(n=x['n'],verdict=x['verdict'],reasons=alerts))
    return dict(publishedPerPair=pairs, coPublished=leakage, additionalAlerts=changes)


result=dict(fixed=replay('fixed',root.parent/'spatial_replay_20261228'),fresh=replay('fresh',root))
(root/'diagnosis_controls.json').write_text(json.dumps(result,indent=2)+'\n')
for k,d in result.items():
    print(k,d['publishedPerPair'],d['coPublished'],[(x['n'],x['verdict'],x['reasons'][0][:18]) for x in d['additionalAlerts']])
