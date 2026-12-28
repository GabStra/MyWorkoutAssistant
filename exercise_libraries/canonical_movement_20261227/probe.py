"""Replay only the inventory boundary on original prompts, before definition generation."""
from pathlib import Path
import sys
from plan_generate import generate,digest
from exercise_library_generator_pkg import discovery,generator
out=Path(__file__).resolve().parent
generate.OUT=out
generate.CACHE=out/'cache'
model=generate.resolve_llm_endpoint().model
client=object() if '--offline' in sys.argv else generate.build_llm_client(max_retries=2)
live=generate.make_call(client,model)
original=discovery.canonical_inventory
import exercise_library_generator_pkg.movement_keys as mk
orig=mk.physical_pairs
def auditpairs(rows,items,motions):
    for r in rows:
        if 'vest' in r['name'].lower() and ('squat' in r['name'].lower() or 'calf' in r['name'].lower()):print(r['name'],r['movementKey'],r['requiredCapabilities'],mk.physical_identity(r,items,motions.get(r['id'])))
    for a,b in orig(rows,items,motions):
        if 'vest' in rows[a]['name'].lower():print(rows[a]['name'],rows[b]['name'])
        yield a,b
mk.physical_pairs=auditpairs
class Complete(Exception):pass
def capture(rows,items,call,workers,report):
    result=original(rows,items,call,workers,report)
    receipt=dict(bindings=report.get('loadBindings',[]),matches=report.get('canonicalMatches',[]),filtered=report['filtered'],
                 before=len(rows),after=len(result),removed=[r['name'] for r in rows if r not in result])
    print(folder,receipt['before'],receipt['after'],receipt['removed'],flush=True)
    name=folder+'-inventory.json'
    if '--offline' in sys.argv:assert generate.read(out/name)==receipt
    else:generate.save(name,receipt)
    raise Complete
discovery.canonical_inventory=capture
for folder,base in [('frozen',out.parent/'blind_generation_20261227'),('unseen',out.parent/'load_roles_20261227/live')]:
    def invoke(client,messages,*args,**kwargs):
        key=digest([model,messages])
        for path in (base/'cache'/key,generate.CACHE/key):
            if path.exists():return path.read_text()
        assert '--offline' not in sys.argv and args[0]=='Comparing movement proposals',args
        return live(messages)
    try:
        generator.generate_exercise_library(client,generate.read(base/'equipment.json'),generate.read(base/'settings.json')['request'],
            inventory_call=invoke,mechanics_call=invoke,use_catalogue=False,audit_passes=0,structured_discovery=False,max_workers=7)
    except Complete:pass
