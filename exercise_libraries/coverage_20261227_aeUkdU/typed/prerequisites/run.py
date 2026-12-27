"""Apply the new checks to the saved execution decisions without looking up any judgments."""
import sys
from pathlib import Path
from plan_generate import generate,digest
from exercise_library_generator_pkg import catalogue_review as review
root=Path(__file__).resolve().parent
generate.OUT=root
generate.CACHE=root.parent/'consistency'/'cache'
generate.CACHE.mkdir(exist_ok=True,mode=0o700)
model=generate.resolve_llm_endpoint().model
if '--live' in sys.argv:
    live=generate.make_call(generate.build_llm_client(max_retries=2),model)
def call(messages):
    if '--live' in sys.argv:
        return live(messages)
    return (generate.CACHE/digest([model,messages])).read_text()
lib=generate.read(root.parents[1]/'broader/library.json')
items={x['id']:x for k in ('equipments','accessoryEquipments') for x in lib[k]}
rows=lib['exerciseDefinitions']
prior=generate.read(root.parent/'execution.json')
if '--fields' in sys.argv:
    result=review.consistency(rows,call,6)
    generate.save('fields.json',result)
elif '--pairs' in sys.argv:
    result=review.duplicates(rows,items,call,6)
    generate.save('links.json',result)
else:
    result=review.audit(rows,items,prior,call,6)
    generate.save('results.json',result)
print(len(result))
