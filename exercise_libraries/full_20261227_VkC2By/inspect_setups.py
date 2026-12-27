"""Cross-check near duplicates and equipment mismatches across both passes."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from plan_generate import generate
root = Path(__file__).resolve().parent
generate.OUT = root
generate.CACHE = root/'comparison-cache'
generate.CACHE.mkdir(mode=0o700,exist_ok=True)
call = generate.make_call(generate.build_llm_client(max_retries=2),generate.resolve_llm_endpoint().model)
library = generate.read(root/'broader/library.json')
items = {x['id']:x for k in ('equipments','accessoryEquipments') for x in library[k]}
rows = library['exerciseDefinitions']
def inspect(primary):
    data = {}
    for i,r in enumerate(rows):
        if r['equipmentId']!=primary: continue
        cues = r['planningProfile'].get('inferred',{})
        data[str(i)] = [r['name'],[items[k]['name'] for k in r['requiredAccessoryEquipmentIds']],cues.get('setupCue'),cues.get('executionCue')]
    prompt = """Independently compare all exercise setups. Each numbered row has name, accessories, setup, execution. Identify likely aliases of the same movement, truncated or malformed names and clear unsupported equipment or execution. Treat each setup as standalone with only the declared equipment and listed accessories. Do not flag minor wording or hypothetical risks. Preserve genuine differences in position, path, loading, attachment or joint action. For aliases keep the most precise row and flag the redundant one, citing its counterpart by number. Return a JSON object mapping flagged row numbers only to a short reason each, or {}."""
    gear = {k:v for k,v in items.get(primary,{}).items() if k in ('type','name','capabilities')}
    result=json.loads(call([dict(role='system',content=prompt),dict(role='user',content=json.dumps([gear,data]))]))
    assert result.keys()<=data.keys()
    return {rows[int(k)]['id']:dict(name=data[k][0],reason=v) for k,v in result.items()}
with ThreadPoolExecutor(3) as pool:
    generate.save('setup-suggestions.json',{k:v for g in pool.map(inspect,[None,*[i['id'] for i in library['equipments']]]) for k,v in g.items()})
