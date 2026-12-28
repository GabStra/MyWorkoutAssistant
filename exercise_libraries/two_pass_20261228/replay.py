"""Isolate deterministic plan ordering from live semantic matching and selection."""
from prepare import *
from exercise_library_generator_pkg.mechanical_novelty import TaskIndex, frontier, prioritize
from exercise_library_generator_pkg.structured_discovery import enumerate_plans
from exercise_library_generator_pkg.incremental import retained_plans

def replay(ref,sources,reverse):
    inv={k:v[::-1] for k,v in gear.items()} if reverse else gear
    index=TaskIndex(inv,(),sources=sources)
    physical={}
    restored=retained_plans(ref,sources,physical_out=physical)
    bound=index.retain(ref,physical)
    offers={}
    for key,primary in index.primary.items():
        raw=enumerate_plans(primary,index.supports)
        plans,page=frontier(raw[::-1] if reverse else raw,primary,index.supports,index)
        prior=[r['plan'] for r in page['covered']]
        offered=prioritize(plans,prior,page,supports=index.supports,index=index,primary=primary)
        offers[str(key)]=[index.offer_id(dict(plan=p,equipmentId=key)) for p in offered]
    return dict(bound=len(bound),restored=len(restored),offers=offers)

if __name__=='__main__':
    import sys
    group=sys.argv[1]
    if group=='one':
        sources=[dict(read(root.parent/k/'library.coverage.json'),exerciseDefinitions=rows(read(root.parent/k/'library.json'))) for k in ('full_cold_20261228/final','extraction_20261228/resume')]
        ref=base
    else:
        path=root/('one/library.json' if (root/'one/library.json').exists() else 'carry/base.json')
        sources=[read(path.with_suffix('.coverage.json'))]
        ref=rows(read(path))
    a,b=[replay(ref,sources,rev) for rev in (False,True)]
    save(root/group/'replay.json',dict(original=a,reversed=b,identical=a==b))
    print(group,len(ref),a['bound'],a['restored'],sum(map(len,a['offers'].values())),a==b)
