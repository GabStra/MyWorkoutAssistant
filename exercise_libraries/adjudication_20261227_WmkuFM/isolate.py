"""Hold all pre-catalogue observations and decisions fixed and vary catalogue review only."""
from pathlib import Path
import json
from plan_generate import generate,digest
from exercise_library_generator_pkg import catalogue_review
from score_three import ROOTS,cohort,metrics
from benchmark import decisions
from collections import Counter
out=Path(__file__).parent
root=out.parent
model=generate.resolve_llm_endpoint().model
summary={}
for group,base in ROOTS.items():
    rows,labels,expected,baseline,_=cohort(group)
    folders=[base/'cache',out/'cache']
    if group!='holdout':
        folders.extend([root/'shared_20261227_cBG7vh/cache',root/'recovery_20261227_Wzvj8s/cache'])
    if group=='previous':
        folders.insert(0,base/'typed/consistency/cache')
        prior=generate.read(base/'typed/execution.json')
        sources=[m for folder in (base,base/'broader') for m in generate.read(folder/'library.coverage.json')['mechanics']]
    else:
        report=generate.read(base/'report.json')
        prior=report['execution']
        sources=report['mechanics']
    lib=generate.read(base/('broader/library.json' if group=='previous' else 'library.json'))
    items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
    def call(messages):
        key=digest([model,messages])
        for folder in folders:
            if (folder/key).exists():return (folder/key).read_text()
        raise RuntimeError(messages[0]['content'][:70])
    values=decisions(rows,catalogue_review.audit(rows,items,prior,call,6,sources=sources))
    full=generate.read(out/(group+'.json'))
    data=[(labels[r['id']],r,v) for r,v in zip(values,full,strict=True)]
    summary[group]=dict(catalogueOnly=metrics(data,0),allStages=metrics(data,1),
                        statusChanges=[l['name'] for l,r,v in data if r['status']!=v['status']])
    print(group,[(metrics(data,i)['detected'],metrics(data,i)['falseAlarms']) for i in [0,1]])
(out/'isolated.json').write_text(json.dumps(summary,indent=2))
