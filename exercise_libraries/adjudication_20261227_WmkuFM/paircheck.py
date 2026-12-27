from score_three import *
from exercise_library_generator_pkg import catalogue_review as review
from plan_generate import generate,digest
folder=Path(__file__).parent
model=generate.resolve_llm_endpoint().model
for g,base in ROOTS.items():
 rows,labels,expected,baseline,_=cohort(g)
 lib=read(base/('broader/library.json' if g=='previous' else 'library.json'))
 items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
 def invoke(messages):
    for cache in [folder/'cache',base/'typed/consistency/cache',base/'cache']:
        f=cache/digest([model,messages])
        if f.exists():return f.read_text()
    raise Exception(messages[0]['content'][:40])
 comp=review._compare
 reports=[]
 def inspect(requests,call,prompt,verdicts,workers):
    got=comp(requests,call,prompt,verdicts,workers)
    reports.append({k:got.get(k,{'verdict':'bad'}) for k,_ in requests})
    return got
 review._compare=inspect
 links=review.duplicates(rows,items,invoke,5)
 review._compare=comp
 for a,b in sorted(expected):
    print(labels[a]['name'],labels[b]['name'],[(v.get((a,b)) or v.get((b,a)) or {}).get('verdict') for v in reports])
    for v in reports:
        x=v.get((a,b)) or v.get((b,a)) or {}
        if x.get('verdict')=='different':print(x['reason'][:130])
