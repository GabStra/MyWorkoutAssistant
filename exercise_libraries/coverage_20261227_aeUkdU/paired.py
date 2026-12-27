"""Isolate instruction repair on the fixed baseline before any discovery changes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from plan_generate import generate, digest
from exercise_library_generator_pkg.planning_profiles import complete_instructions, INSTRUCTIONS
from exercise_library_generator_pkg.physical_requirements import issues
root=Path(__file__).resolve().parent
base=root.parent/'full_20261227_VkC2By'
generate.OUT=root
generate.CACHE=root/'paired-cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
model=generate.resolve_llm_endpoint().model
call=generate.make_call(generate.build_llm_client(max_retries=2),model)
def invoke(client,messages,*args,**kwargs):
    key=digest([model,messages])
    for folder in (generate.CACHE,root/'cache',root/'broader/cache'):
        if (folder/key).exists():
            return (folder/key).read_text()
    if '--offline' in sys.argv:
        raise ValueError('Missing paired response')
    return call(messages)
gear=generate.read(base/'equipment.json')
items={r['id']:r for group in gear.values() for r in group}
rows=generate.read(base/'broader/library.json')['exerciseDefinitions']
def check(row):
    cues=row['planningProfile']['inferred']
    missing=[k for k in INSTRUCTIONS if k not in cues]
    original=dict(cues)
    decisions=complete_instructions(row,items,None,(invoke,invoke))
    assert all(cues.get(k)==v for k,v in original.items())
    return dict(id=row['id'],name=row['name'],missing=missing,decisions=decisions,
        remaining=[k for k in INSTRUCTIONS if k not in cues],equipmentFlags=issues(row,gear))
with ThreadPoolExecutor(3) as pool:
    results=list(pool.map(check,rows))
print(len(rows),sum(bool(x['missing']) for x in results),sum(bool(x['remaining']) for x in results),sum(bool(x['equipmentFlags']) for x in results))
if '--offline' in sys.argv:
    assert results==generate.read(root/'paired.json')
else:
    generate.save('paired.json',results)
