import json,sys
from pathlib import Path
from plan_generate import generate,digest
from score_relations import compare
from exercise_library_generator_pkg.catalogue_review import relationship_vetoes
from exercise_library_generator_pkg import relation_review as rr
out=Path(__file__).resolve().parent
generate.CACHE=out/'cache'
model=generate.resolve_llm_endpoint().model
if '--live' in sys.argv:
    live=generate.make_call(generate.build_llm_client(max_retries=1),model)
def call(messages):
    path=generate.CACHE/digest([model,messages])
    if path.exists(): return path.read_text()
    if '--live' not in sys.argv: raise RuntimeError('missing response')
    return live(messages)
sets={'historical':out.parent/'relations_20261227/blind_pairs.json','prior':out.parent/'ownership_20261227/blind.json','blind':out/'blind.json'}
for name,path in sets.items():
    if name not in sys.argv: continue
    cases=json.loads(path.read_text())
    if name=='prior': cases=cases['triplets']
    texts={r['id']:[rr.describe(r[k]) for k in ('original','equivalent','foil')] for r in cases}
    base=compare(cases)
    ids={(k,i):t for k,ts in texts.items() for i,t in enumerate(ts)}
    metrics=dict(falseVeto=(0,1),detected=(0,2),transferred=(1,2))
    pairs=[((k,i),(k,j)) for k in texts for i,j in metrics.values()]
    proofs=relationship_vetoes(ids,pairs,call,8)
    report={k:{m:proofs.get(((k,i),(k,j))) for m,(i,j) in metrics.items()} for k in texts}
    print(name,len(texts))
    for mode in ('baseline','structured','combined'):
        print(mode,[sum((mode!='structured' and base[i][k]) or (mode!='baseline' and bool(report[i][k])) for i in base) for k in metrics])
    result=dict(baseline=base,structured=report)
    dest=out/(name+'-results.json')
    if '--verify' in sys.argv: assert result==json.loads(dest.read_text())
    else: dest.write_text(json.dumps(result,indent=2))
