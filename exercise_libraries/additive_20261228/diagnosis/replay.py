"""Read-only, no generation. Replay only the final gate with earlier holds fixed."""
from cases import *
from copy import deepcopy
from unittest.mock import patch
from collections import Counter
from exercise_library_generator_pkg import movement_cycle as cycle, publication as gate, movement_identity as identity
from exercise_library_generator_pkg.movement_keys import physical_setup
from exercise_library_generator_pkg.resistance import LoadPath
base=read('../full_cold_20261228/architecture/after/reference.json')['exerciseDefinitions']
rows=[r for r in read('planning.json')['exerciseDefinitions'] if r['id'] in d['movementPlans']]
items={r['id']:r for g in read('equipment.json').values() for r in g}
by={r['id']:r for r in audit}
original={r['id'] for r in audit if r['status']=='PASS'}
assert len(rows)==62 and len(by)==70
def numbers(keys):return sorted(by[k]['n'] for k in keys)
def archived_plans():
    from exercise_library_generator_pkg.movement_contract import _facts
    plans = {}
    for folder in ('full_cold_20261228/final', 'extraction_20261228/resume'):
        path = f'../{folder}/library'
        source = {r['id']: r for r in read(path+'.json')['exerciseDefinitions']}
        evidence = read(path+'.coverage.json')['movementPlans']
        for row in base:
            key = row['id']
            if key in source and key in evidence and _facts(row) == _facts(source[key]):
                assert all(row[k] == source[key][k] for k in row if k != 'planningProfile')
                assert plans.setdefault(key, evidence[key]) == evidence[key]
    return plans

def replay(*modes):
    report=deepcopy(d)
    for k in ('publicationDecisions','publicationHolds','reviewQueue','publicationReview'):report.pop(k,None)
    order=rows[::-1] if 'reverse' in modes else rows
    if 'diagonal' in modes or 'split' in modes:
        for r in rows:
            key=r['id']
            obs=report['movementCycles'][key]
            m=report['movementPlans'][key]['movement']
            e=report['physicalIdentities'].get(key) or {}
            ext=m.get('extension',{})
            if 'diagonal' in modes and ext.get('kind')=='diagonal':
                forces=ext['anchor']
                steps=obs['transitions']
                if steps and steps[0]['travel'] in ext['travel'] and all(
                    LoadPath('anchor','handle','effort',f,t,None,None).work()=='opposes'
                    for f,t in zip(forces,ext['travel'],strict=True)):
                    # Change only the force component for the archived vertical observation.
                    plan=deepcopy(report['movementPlans'][key])
                    plan['equipment']['anchor']=forces[ext['travel'].index(steps[0]['travel'])]
                    test=dict(protocol=obs['protocol'],transitions=deepcopy(steps),review=[],conflicts=[])
                    cycle._constraints(test,plan,items[r['equipmentId']]['type'])
                    assert [s['externalWork'] for s in test['transitions']]==['opposes','assists']
                    assert not test['review'] and not test['conflicts']
                    obs['review']=[s for s in obs['review'] if s!='Resistance has no component along the reported path']
            if 'split' in modes and e.get('stance')=='split' and m.get('pattern')=='lunge':
                # Sensitivity only, assuming a fresh reading confirmed continued stance and working side.
                if e.get('laterality')=='bilateral' and m.get('laterality')=='unilateral':
                    e['laterality']='unilateral'
                obs['review']=[s for s in obs['review'] if s!='Unclosed position transition: split to standing']
    if 'restore' in modes:
        report['retainedMovementPlans'] = archived_plans()
        print('Matched prior plans', len(report['retainedMovementPlans']))
    if 'missing' in modes:
        kept={r['id']:r for r in base}
        for r in rows:
            key=r['id']
            for peer in identity.links(report).get(key,()):
                if peer in kept and physical_setup(r,items)==physical_setup(kept[peer],items) and peer not in report.get('retainedMovementPlans',{}):
                    report['movementCycles'][key]['review'].append('Prior prescription unknown with two matching votes')
    with patch.object(cycle,'screen',return_value=None):
        gate.screen(order,base,items,report,{})
    verdicts=report['publicationDecisions']
    if not modes:assert all(verdicts[k]==d['publicationDecisions'][k] for k in verdicts) and len(verdicts)==62
    active={k for k,v in verdicts.items() if v=='PASS'}
    good=sum(clean(by[k]) for k in active)
    return dict(published=len(active),usable=good,precision=round(100*good/len(active),1),gained=numbers(active-original),removed=numbers(original-active))
modes=[(),("restore",),("restore","diagonal"),('reverse',),('missing',),('diagonal',),('split',),('missing','diagonal'),('missing','diagonal','split'),('missing','diagonal','split','reverse')]
results={'+'.join(s) or 'original':replay(*s) for s in modes}
print(results)
(out/'results.json').write_text(json.dumps(results,indent=2)+'\n')
