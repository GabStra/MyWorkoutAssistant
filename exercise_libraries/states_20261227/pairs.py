import json,sys
from pathlib import Path
import exercise_library_generator_pkg as pkg
previous = '--previous' in sys.argv
reader = '--reader' in sys.argv
if reader: pkg.__path__.insert(0, str(Path(__file__).resolve().parent/'reader'))
if previous:
    pkg.__path__.insert(0, str(Path(__file__).resolve().parent/'before'))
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
    for folder in ('spatial_20261227','properties_20261227','working_20261227','frames_20261227','aligned_20261227','phase_signatures_20261227','events_20261227','structured_pairs_20261227'):
        old=out.parent/folder/'cache'/path.name
        if old.exists():return old.read_text()
    if path.exists(): return path.read_text()
    if '--live' not in sys.argv: raise RuntimeError('missing response')
    return live(messages)
sets={'historical':out.parent/'relations_20261227/blind_pairs.json','prior':out.parent/'ownership_20261227/blind.json','blind':out.parent/'structured_pairs_20261227/blind.json','unseen':out.parent/'events_20261227/unseen.json','new':out.parent/'phase_signatures_20261227/inputs/blind.json','heldout':out.parent/'aligned_20261227/inputs/heldout.json','confirmation':out.parent/'aligned_20261227/inputs/confirmation.json','freshset':out.parent/'frames_20261227/inputs/fresh.json','validation':out.parent/'frames_20261227/inputs/validation.json','working':out.parent/'working_20261227/inputs/blind.json','properties':out.parent/'properties_20261227/inputs/blind.json','spatial':out.parent/'spatial_20261227/inputs/blind.json','states':out/'inputs/blind.json'}
for name,path in sets.items():
    if name not in sys.argv: continue
    cases=json.loads(path.read_text())
    if name=='prior': cases=cases['triplets']
    texts={r['id']:[r[k] for k in ('original','equivalent','foil')] for r in cases}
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
    dest=out/(('previous-' if previous else 'reader-' if reader else '')+name+'-results.json')
    if '--verify' in sys.argv: assert result==json.loads(dest.read_text())
    else: dest.write_text(json.dumps(result,indent=2))
