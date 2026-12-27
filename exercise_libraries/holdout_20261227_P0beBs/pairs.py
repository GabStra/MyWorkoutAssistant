from pathlib import Path
import json
from plan_generate import generate,digest
from exercise_library_generator_pkg import catalogue_review as review
root=Path(__file__).parent
base=root.parent/'coverage_20261227_aeUkdU'
lib=generate.read(base/'broader/library.json')
rows=lib['exerciseDefinitions']
items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
model=generate.resolve_llm_endpoint().model
def invoke(messages):return (base/'typed/consistency/cache'/digest([model,messages])).read_text()
stages={}
orig=review._read
def collect(requests,call,prompt,*args):
    values=orig(requests,call,prompt,*args)
    stages[prompt]=values
    return values
review._read=collect
links=review.duplicates(rows,items,invoke,8)
names={r['id']:r['name'] for r in rows}
peers=review.neighbors([r for r in rows if all(review._facts(r).get(k) for k in ('setupCue','executionCue'))],items,limit=len(rows))
results=[]
for r in generate.read(root/'prior.json'):
 if r['category']!='duplicate':continue
 k,v=r['id'],r['peer']
 ranks=[peers[a].index(b)+1 if b in peers[a] else None for a,b in [(k,v),(v,k)]]
 pair=tuple(sorted((k,v)))
 result=dict(name=names[k],peer=names[v],rank=ranks,confirmed=stages[review._CONFIRM].get(pair),difference=stages[review._DIFFERENCE].get(pair),linked=v in links.get(k,{}))
 print(result);results.append(result)
(root/'pair_trace.json').write_text(json.dumps(results,indent=2))
audit=generate.read(base/'typed/independent/audit.json')
by_n={r['n']:r['id'] for r in audit}
gold={tuple(sorted((r['id'],by_n[r['duplicateOf']]))) for r in audit if r.get('duplicateOf')}
candidate={p for p,x in stages[review._CONFIRM].items() if x['verdict']=='same'}
linked={tuple(sorted((k,v))) for k,options in links.items() for v in options}
print(len(gold),'reference pairs')
for group,pp in [('confirmed',candidate),('linked',linked),('excluded',candidate-linked)]:
 print(group,len(pp),len(pp&gold))
 if group=='excluded':
  for a,b in sorted(pp): print((a,b) in gold,names[a],names[b],stages[review._DIFFERENCE].get((a,b)))
modes={r['id']:review._facts(r).get('laterality') for r in rows}
no_veto={(a,b) for a,b in candidate if not (modes[a] and modes[b] and modes[a]!=modes[b])}
print('added without difference',len(no_veto-linked),len((no_veto-linked)&gold))
print('missing peer',[(r['name'],r.get('duplicateOf')) for r in audit if r['category']=='duplicate' and not r.get('duplicateOf')])
