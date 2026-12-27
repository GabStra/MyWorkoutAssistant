"""Hold generation, model observations and earlier stages fixed. Disable only additional cue rules."""
from blind import read,root,save
from plan_generate import digest
from exercise_library_generator_pkg import catalogue_review as review
from unittest.mock import patch
model=read('settings.json')['model']
def call(messages):
    return (root/'cache'/digest([model,messages])).read_text()
lib=read('library.json')
items={r['id']:r for k in ('equipments','accessoryEquipments') for r in lib[k]}
rows=lib['exerciseDefinitions']
report=read('report.json')
def run():
    return review.audit(rows,items,report['execution'],call,7)
def rack(row,items,facts):
    if facts.get('preparation')=='rack':
        linked=[row.get('equipmentId'),*(row.get('requiredAccessoryEquipmentIds') or [])]
        if not any('RACKED_BAR_SUPPORT' in items.get(k,{}).get('capabilities',[]) for k in linked):
            yield 'Rack preparation has no linked rack support.'
assert run()==report['catalogueReview']
with patch.object(review,'phase_conflicts',return_value=[]),patch.object(review,'prerequisites',rack):
    old=run()
changes=[]
for r,b,a in zip(rows,old,report['catalogueReview'],strict=True):
    assert b['id']==r['id']==a['id']
    if b['reasons']!=a['reasons']:
        changes.append(dict(name=r['name'],before=b['status'],after=a['status'],added=[s for s in a['reasons'] if s not in b['reasons']]))
save('ablation.json',changes)
print(len(rows),len(changes))
