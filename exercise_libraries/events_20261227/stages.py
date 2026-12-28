"""Attribute incremental vetoes to the first question that reached the verifier."""
from collections import Counter
from pairs import sets, out, call, rr, json
from exercise_library_generator_pkg.structured_relations import differences, event_questions

for name,path in sets.items():
    if not (out/(name+'-results.json')).exists():
        continue
    cases=json.loads(path.read_text())
    if name=='prior':
        cases=cases['triplets']
    before,after=[json.loads((out/(p+name+'-results.json')).read_text()) for p in ('previous-','')]
    result=Counter()
    for case in cases:
        key=case['id']
        texts=[rr.describe(case[k]) for k in ('original','equivalent','foil')]
        facts=rr.grounded(texts,call,1)
        for i,j,metric in [(0,2,'detected'),(1,2,'transferred'),(0,1,'falseVeto')]:
            if before['baseline'][key][metric] or before['structured'][key][metric]:
                continue
            left,right=texts[i],texts[j]
            a,b=facts[left],facts[right]
            if not a or not b:
                stage='empty'
            elif differences(a,b):
                stage='previous claims'
            else:
                q=event_questions(a,b,left,right)
                stage=('no question' if not q else 'changed citations' if isinstance(q[0],dict)
                       else 'order' if q[0].startswith('Check actual order') else 'role')
            result[stage,metric,bool(after['structured'][key][metric])]+=1
    print(name,sorted(result.items()))
