"""Counterfactual only. Accept an unambiguous single-slot no-issue response on the last retry."""
from blind import read,save,root
import json
from plan_generate import digest
from exercise_library_generator_pkg.mechanics import _unique
from exercise_library_generator_pkg.movement_contract import _critique
from exercise_library_generator_pkg.catalogue_review import consistency
from exercise_library_generator_pkg.evidence_gaps import Gap
from collections import Counter
audit=read('audit.json')
library=read('library.json')
report=read('report.json')
model=read('settings.json')['model']
candidate=read('without_new_roles.json')
changes=[v['id'] for v,w in zip(report['catalogueReview'],candidate,strict=True) if any(v.get(k)!=w.get(k) for k in ('id','status','reasons','duplicateOf'))]
assert changes==[]
def call(messages):
    reply=(root/'cache'/digest([model,messages])).read_text()
    if 'Return only M0.' in messages[0]['content'] and list(json.loads(messages[1]['content'])['slots'])==['M0']:
        try:v=json.loads(reply,object_pairs_hook=_unique)
        except ValueError:return reply
        if _critique(v) and v['issue']=='none':return json.dumps(dict(M0=v))
    return reply
cases=consistency(library['exerciseDefinitions'],call,7,False)
out=dict(changedByNewRoles=changes,recovered=[],cleared=[],missed=[],falseAlarms=[])
for r in audit:
    d=r['catalogueReview']
    reasons=d['reasons']
    if Gap.FIELDS in reasons and (cases[r['id']]['initial'] or {}).get('issue')=='none':
        out['recovered'].append(r['name'])
        reasons=[x for x in reasons if x!=Gap.FIELDS]
        if not reasons:out['cleared'].append(r['name'])
    if r['label']['verdict']=='issue' and not reasons:out['missed'].append(r['name'])
    if r['label']['verdict']=='ok' and reasons:out['falseAlarms'].append(r['name'])
print({k:len(v) for k,v in out.items()})
print(out['cleared'])
print(out['falseAlarms'])
save('sensitivity.json',out)
