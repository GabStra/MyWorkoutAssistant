"""Reconcile reviewed projections with published library and the frozen prior audit."""
import json, hashlib, sys
from pathlib import Path
from collections import Counter
from prepare import root, read, project
from score_three import cohort
from exercise_library_generator_pkg.discovery import selection_key
from workout_generator_pkg.library_profiles import validate_profile
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
prev=root.parent/'coverage_20261227_aeUkdU'
audit=root/'audit'
def dump(name,x):
    (root/name).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def gear(r):return r['primary'] or 'Accessories only'
def pairs(data):
    return {(gear(x),p) for x in data for p in x.get('patterns',[])}
def summarize(rows):
    clean=[x for x in rows if x['verdict']=='ok']
    return dict(total=len(rows),verdicts=Counter(x['verdict'] for x in rows),
                issues=Counter(x['category'] for x in rows if x['verdict']=='issue'),
                duplicate_links=sum(bool(x.get('duplicateOf')) for x in rows),
                patterns=len(pairs(rows)),unclassified=sum(not x.get('patterns') for x in rows),
                ok_patterns=len(pairs(clean)),equipment={g:dict(total=len(group),**Counter(r['verdict'] for r in group))
                   for g in sorted(set(map(gear,rows))) if (group:=[r for r in rows if gear(r)==g])})
def previous():
    rows,labels,_,_,_=cohort('previous')
    equipment=read(root/'equipment.json')
    assert all(read(prev/'broader/library.json')[k]==v for k,v in equipment.items())
    before=[labels[r['id']] for r in rows]
    assert len(set(r['n'] for r in before))==len(rows)==296
    return rows,before
def current():
    path=root/'broader/library.json'
    lib=read(path)
    items={r['id']:r for k in ('equipments','accessoryEquipments') for r in lib[k]}
    rows=lib['exerciseDefinitions']
    byname={r['name']:r for r in rows}
    assert len(rows)==len(byname)==len({r['id'] for r in rows})
    assert rows==read(root/'audit-input.json')+read(root/'broader/audit-input.json')
    loaded=_load_exercise_library_payload(str(path))['exerciseDefinitions']
    for raw,app in zip(rows,loaded,strict=True):
        assert all(raw[k]==app[k] for k in raw if k not in ('muscleGroups','secondaryMuscleGroups','planningProfile'))
        assert set(raw['muscleGroups']+raw['secondaryMuscleGroups'])==set(app['muscleGroups']+app['secondaryMuscleGroups'])
        assert raw['planningProfile']['inferred']==app['planningProfile']['inferred']
        for x in (app,raw):validate_profile(x['planningProfile'],x,items)
    projections=read(audit/'all.json')
    source={x['name']:x for x in project(lib)}
    assert len(source)==len(projections)==len(rows)
    for x in projections:assert x==dict(source[x['name']],n=x['n'])
    return rows,projections,items

def overlap(old,new,items):
    def index(rows):
        result={}
        for r in rows:
            key=selection_key(r,items)
            assert key not in result,(key,r['name'])
            result[key]=r
        return result
    a,b=index(old),index(new)
    return dict(matched={b[k]['name']:a[k]['name'] for k in sorted(a.keys()&b.keys(),key=str)},
                added=sorted(b[k]['name'] for k in b.keys()-a.keys()),
                absent=sorted(a[k]['name'] for k in a.keys()-b.keys()))
def score():
    old,prior=previous()
    if '--before' in sys.argv:
        print(summarize(prior));return
    rows,views,items=current()
    changes=overlap(old,rows,items)
    dump('setup-overlap.json',changes)
    if '--overlap' in sys.argv:
        print({k:len(v) for k,v in changes.items()});return
    for name,digest in read(audit/'freeze.json').items():
        assert hashlib.sha256((audit/name).read_bytes()).hexdigest()==digest,name
    labels=read(audit/'labels.json')
    assert len(labels)==len(views)
    report=[read(f/'library.coverage.json') for f in (root,root/'broader')]
    reviews={v['id']:v for r in report for v in r['catalogueReview']}
    assert len(reviews)==len(rows)
    rows_by_name={r['name']:r for r in rows}
    current_rows=[]
    for view,verdict in zip(views,labels,strict=True):
        assert view['n']==verdict['n']
        i=rows_by_name[view['name']]['id']
        decision=reviews[i]
        current_rows.append(dict(view,**dict(id=i,validator=decision['status'],flags=decision['reasons'],
                                 duplicateName=views[verdict['duplicateOf']-1]['name'] if verdict.get('duplicateOf') else None),
                                 **verdict))
    dump('audit.json',current_rows)
    lookup={r['name']:r for r in prior}
    matches=changes['matched']
    clean=lambda data:[r for r in data if r['verdict']=='ok']
    a,b=map(pairs,(clean(prior),clean(current_rows)))
    summary=dict(previous=summarize(prior),fresh=summarize(current_rows),
                 overlap={k:len(v) for k,v in changes.items()},ok_pattern_gains=sorted(b-a),ok_pattern_losses=sorted(a-b),
                 matched_changes=Counter(lookup[matches[r['name']]]['verdict']+' to '+r['verdict'] for r in current_rows if r['name'] in matches),
                 alerts=Counter(r['verdict']+' '+r['validator'] for r in current_rows),
                 stages=[dict(selected=len(r['selected']),published=len(r['published']),unresolved=len(r['unresolved']),
                            calls=Counter(x[0] for x in read(folder/'usage.json'))) for r,folder in zip(report,[root,root/'broader'])])
    dump('summary.json',summary)
    print(summary)
if __name__=='__main__':score()
