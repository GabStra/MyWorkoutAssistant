"""Offline diagnostic only. Run from repository root with PYTHONPATH=."""
import hashlib, json, subprocess, sys, tempfile, time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from exercise_library_generator_pkg import generator as g, movement_cycle, publication
from exercise_library_generator_pkg.incremental import Update

baseline=Path(__file__).resolve().parent
out=baseline/'after'
out.mkdir(exist_ok=True)
new=baseline.parent
frozen=json.loads((baseline/'frozen.json').read_text())
old=new.parent/'extraction_20261228'
inputs={}
def read(path):
    data=path.read_bytes()
    inputs[str(path.relative_to(new.parent))]=hashlib.sha256(data).hexdigest()
    assert inputs.items() <= frozen.items(), path
    return json.loads(data)
def save(name,value):
    (out/name).write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')
base=read(old/'resume/library.json')
cold=read(new/'final/library.json')
gear=read(new/'equipment.json')
audit=read(new/'audit.json')
pairs=read(new/'equivalents.json')
items=g._all_equipment_items(gear)
def rows(lib):return lib['exerciseDefinitions']
def clean(r):return r['verdict']=='ok' and not r['target']
def tally(rs):
    return dict(total=len(rs),clean=sum(map(clean,rs)),target=sum(bool(r['target']) for r in rs),
                **Counter(r['verdict'] for r in rs))
def signature(r):
    profile=r['planningProfile']['inferred']
    return r['id'],r['name'],profile['setupCue'],profile['executionCue'],tuple(sorted(r['muscleGroups']))
labels={}
for name,source in [('saved',base),('cold',cold)]:
    byid={r['id']:r for r in audit[name] if r['status']=='PASS'}
    assert len(byid)==len(rows(source))
    for r in rows(source):
        a=byid[r['id']]
        assert signature(r)==(a['id'],a['name'],a['setup'],a['execution'],tuple(a['primary']))
        labels[signature(r)]=a
def grade(lib):
    selected=[labels[signature(r)] for r in rows(lib)]
    ns={r['n']:r['name'] for r in selected}
    dup=[[ns[p['a']],ns[p['b']]] for p in pairs if p['equivalent'] and p['a'] in ns and p['b'] in ns]
    return dict(**tally(selected),aliases=dup)
def subset(lib,predicate):return dict(lib,exerciseDefinitions=[r for r in rows(lib) if predicate(labels[signature(r)])])
# Only the hash-pinned historical fixtures can be rebound for this controlled replay.
# Production imports cannot grant approvals to unsigned historical instructions.
from workout_generator_pkg.library_profiles import binding
from exercise_library_generator_pkg.planning_profiles import bind_requirements
for source,receipt in [(base,read(old/'evidence/updated_report.json')),
                       (cold,read(new/'final/library.coverage.json'))]:
    offered=receipt.get('catalogueMatches',[])+[v['candidate'] for v in receipt['physicalPlans'].values()]
    dependencies={g._candidate_key(c):c.get('requiredCapabilities',[]) for c in offered}
    for row in rows(source):
        row['planningProfile']['binding']=binding(row,items)
        bind_requirements(row,items,dependencies.get(g._candidate_key(row),[]))
approved=subset(base,clean)
def run(lib,other=None,aliases=None):
    update=Update(lib,gear,aliases)
    result=update.merge(other) if other else update.publish([])
    assert rows(result)[:len(rows(lib))]==rows(lib)
    return result,update.report
raw,report=run(base,cold)
aliases=dict(grade(raw)['aliases'])
names={r['name'] for r in rows(base)}
aliases={a:b for x,y in aliases.items() for a,b in [(x,y) if x in names else (y,x)]}
def curated(lib,other):
    used={r['name'] for r in rows(lib)}
    return run(lib,other,{a:b for a,b in aliases.items() if a in used})
cases={'previous':grade(base),'fresh':grade(cold),'rawMerge':grade(raw),'reviewedBase':grade(run(approved)[0])}
for name,lib,other in [('previousPlusAliases',base,cold),('reviewedPlusFresh',approved,cold),('bothReviewed',approved,subset(cold,clean))]:
    result,rep=curated(lib,other)
    cases[name]=dict(grade(result),added=len(rep['added']),held=len(rep['needsReview']))
    if name=='bothReviewed':
        again=run(result,other)[0]
        assert rows(result)==rows(again)
        reference=json.loads((baseline/'candidate_ids.json').read_text())
        assert [r['id'] for r in rows(result)]==reference
        save('reference.json',result)
times=[]
with tempfile.TemporaryDirectory() as folder:
    dest=Path(folder)/'merge.json'
    prior_file=Path(folder)/'prior.json'
    new_file=Path(folder)/'fresh.json'
    prior_file.write_text(json.dumps(base))
    new_file.write_text(json.dumps(cold))
    for _ in range(3):
        start=time.perf_counter()
        subprocess.run([sys.executable,'exercise_library_generator.py','--skip-capabilities','--equipment-file',str(new/'equipment.json'),'--base-library',str(prior_file),'--merge-reviewed',str(new_file),'--output-file',str(dest)],check=True,capture_output=True)
        times.append(round(time.perf_counter()-start,3))
        assert json.loads(dest.read_text())==raw
cases['cliSeconds']=times
print('merge',cases)
save('reuse.json',cases)

# Compare decision rules while retaining the exact independent observations.
def replay(group,lib,source):
    decisions=source['publicationDecisions']
    keys=source['movementPlans'].keys()
    tested=[r for r in rows(lib) if r['id'] in keys]
    truth={r['id']:r for r in audit[group]}
    assert len(tested)==len(keys)
    def score(mode):
        d=deepcopy(source)
        for k in ['publicationHolds','publicationDecisions','reviewQueue','publicationReview']:d.pop(k,None)
        if mode=='noSpatial':d.pop('spatialReadings')
        if mode=='noTitle':d.pop('titleRequirements')
        if mode=='noIdentityLinks':d.pop('identityChecks')
        if mode=='noMetadata':d['metadataChecks']={}
        if mode=='noCycle':
            for v in d['movementCycles'].values():v.update(missing=[],review=[],conflicts=[])
        # Reuse the archived cycle outcome including verification. Never synthesize observations.
        with patch.object(movement_cycle,'screen',return_value=None):
            publication.screen(tested,[],items,d,{})
        scores=d['publicationDecisions']
        if mode=='full':assert all(scores[k]==decisions[k] for k in keys)
        return dict(passed=tally([truth[k] for k in keys if scores[k]=='PASS']),
                    gained=tally([truth[k] for k in keys if scores[k]=='PASS' and decisions[k]!='PASS']),
                    lost=tally([truth[k] for k in keys if scores[k]!='PASS' and decisions[k]=='PASS']))
    return {m:score(m) for m in ['full','noSpatial','noTitle','noIdentityLinks','noMetadata','noCycle']}
ablate={}
for group,lib,source in [('cold',read(new/'final/planning.json'),read(new/'final/library.coverage.json')),
                         ('replay',{'exerciseDefinitions':read(old/'evidence/updated_rows.json')},read(old/'evidence/updated_report.json'))]:
    ablate[group]=replay(group,lib,source)
    for k,v in ablate[group].items():print(group,k,v['gained'],v['lost'])
save('gates.json',ablate)

from workout_generator_pkg.interactive_shell import _load_exercise_library_payload as load
def ids(lib):return {r['id'] for r in rows(lib)}
def probe(subject, source, equipment):
    published=Update(subject,equipment).publish([])
    downstream=load(str(source),equipment)
    assert ids(published)==ids(downstream)
    restored=Update(published,gear).publish([])
    assert {r['id']:r for r in rows(restored)}=={r['id']:r for r in rows(subject)}
    assert all(r['planningProfile']['revision'] for r in rows(downstream))
    return ids(published)
def equipment_checks(subject, source):
    checks={}
    source.write_text(json.dumps(subject))
    assert probe(subject,source,gear)==ids(subject)
    for group,group_items in gear.items():
        for item in group_items:
            k=item['id']
            without=deepcopy(gear)
            without[group]=[i for i in without[group] if i['id']!=k]
            expected={r['id'] for r in rows(subject) if k not in g._linked_equipment_ids(r)}
            assert probe(subject,source,without)==expected
            assert k not in g._all_equipment_items(load(str(source),without))
            changed=deepcopy(gear)
            g._all_equipment_items(changed)[k]['name']+=' renamed'
            assert probe(subject,source,changed)==ids(subject)
            check=checks[item['name']]=dict(removed=len(rows(subject))-len(expected),rename=len(rows(subject)),lost={})
            for cap in item.get('capabilities',[]):
                changed=deepcopy(gear)
                g._all_equipment_items(changed)[k]['capabilities'].remove(cap)
                active=probe(subject,source,changed)
                assert expected <= active
                check['lost'][cap]=sorted(r['name'] for r in rows(subject) if r['id'] not in active)
    return checks
with tempfile.TemporaryDirectory() as folder:
    source=Path(folder)/'library.json'
    checks=equipment_checks(cold,source)
    save('reference_equipment.json',equipment_checks(result,source))
    for field in ('setupCue','executionCue'):
        blocked=0
        for row in rows(result):
            edited=deepcopy(row)
            edited['planningProfile']['inferred'][field]='Pause here.'
            assert signature(row)!=signature(edited)
            bad=dict(gear,schemaVersion=2,exerciseDefinitions=[edited])
            source.write_text(json.dumps(bad))
            for action in (lambda:Update(bad,gear),lambda:load(str(source),gear)):
                try:action()
                except ValueError as exc:
                    assert 'Stale planning profile' in str(exc)
                else:raise AssertionError((row['id'],field))
            blocked+=1
        checks[field]=blocked
assert inputs==frozen
save('changes.json',checks)
print('Reference',len(reference),'cable',checks['Cable'],'edited cues',checks['setupCue']+checks['executionCue'])

# Feed the full reference back as discovery proposals. Forbid any model review.
from exercise_library_generator_pkg import structured_discovery
def repeat_scope(*args, retained, **kwargs):
    return [dict(r,requiredCapabilities=[v for caps in r['planningProfile']['requiredCapabilities'].values()
                                        for v in caps]) for r in retained]
def forbidden(*args,**kwargs):
    raise AssertionError('Model invoked for unchanged movement')
report={}
with patch.object(structured_discovery,'discover_scope',repeat_scope):
    unchanged=g.generate_exercise_library(None,gear,base_library=result,structured_discovery=True,
        use_catalogue=False,audit_passes=0,coverage_report=report,inventory_call=forbidden,
        chat_call=forbidden,reasoner_call=forbidden,planning_calls=(forbidden,forbidden))
assert rows(unchanged)==rows(result) and not report['selected']
assert sum(s['count'] for s in report['inventoryScopes'])==len(reference)
save('repeat.json',dict(proposed=len(reference),retained=len(rows(unchanged)),selected=report['selected'],
                        matched=len(report['update']['matched']),modelCalls=0))
