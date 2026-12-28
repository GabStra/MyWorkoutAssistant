"""Count which gates dropped each contrast without further model requests."""
from pairs import sets, out, call, rr, json
from exercise_library_generator_pkg.structured_relations import differences
for name, path in sets.items():
    cases=json.loads(path.read_text())
    if name=='prior': cases=cases['triplets']
    reads=rr.grounded([rr.describe(case[k]) for case in cases for k in ('original','equivalent','foil')],call,1)
    report=json.loads((out/(name+'-results.json')).read_text())
    print(name,len(reads),'empty',sum(not r for r in reads.values()))
    for key,i,j in [('falseVeto','original','equivalent'),('detected','original','foil'),('transferred','equivalent','foil')]:
        raw={case['id'] for case in cases if differences(reads[rr.describe(case[i])],reads[rr.describe(case[j])])}
        base={k for k,r in report['baseline'].items() if r[key]}
        confirmed={k for k,r in report['structured'].items() if r[key]}
        print(key,'raw',len(raw),'confirmed',len(confirmed),'baseline',len(base),'combined',len(base|confirmed))
        if name=='blind':print('proposed',sorted(raw),'confirmed',sorted(confirmed))
