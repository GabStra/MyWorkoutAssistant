import runpy,sys,json
from pathlib import Path
from exercise_library_generator_pkg import planning_profiles as p
from plan_generate import generate,digest
base=Path(__file__).parent
root=base/'unified'
model=generate.resolve_llm_endpoint().model
for r in generate.read(root/'checkpoint.json')['exerciseDefinitions']:
 pr=r['planningProfile']
 if not pr.get('planError'):continue
 gear=generate.read(root/'equipment.json')
 items={x['id']:x for k in gear for x in gear[k]}
 opts=p.choices(r,items,pr['derived']['muscles']['primary'])
 inputs={k:v for k,v in pr['derived'].items() if k!='selectableLoad'}
 inputs['planChoices']=opts
 def call(client,messages,*args,**kwargs):
    s=(root/'cache'/digest([model,messages])).read_text()
    data=json.loads(s)['M0']['movementPlan']
    print(r['name'],{k:v for k,v in data.items() if k!='actions' and v not in opts.get(k,p.CHOICES.get({'pattern':'patterns'}.get(k,k),'').split())},data.get('actions'),data.get('prescription'))
    raise StopIteration
 try:p._classify(None,(call,call),{'M0':inputs})
 except StopIteration:pass
