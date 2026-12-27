"""Reproduce the full isolated generation. Reuse only identical model and message inputs from the baseline."""
from pathlib import Path
import sys, time, json
from plan_generate import generate, digest
from exercise_library_generator_pkg.generator import generate_exercise_library

out = Path(__file__).resolve().parent
baseline = out.parent / 'full_20261227_VkC2By'
broad = '--broader' in sys.argv
base = generate.read(out/'library.json') if broad else None
if broad:
    baseline = baseline / 'broader'
    out = out / 'broader'
    out.mkdir(exist_ok=True)
generate.OUT = out
generate.CACHE = out / 'cache'
generate.CACHE.mkdir(exist_ok=True, mode=0o700)
gear = generate.inputs()[2]
model = generate.resolve_llm_endpoint().model
generate.save('equipment.json',gear)
client = generate.build_llm_client(max_retries=2)
call = generate.make_call(client, model)
def invoke(client, messages, *args, **kwargs):
    path = baseline / 'cache' / digest([model,messages])
    if path.exists():
        return path.read_text()
    if '--offline' in sys.argv:
        return (generate.CACHE / digest([model,messages])).read_text()
    return call(messages)
def checkpoint(data):
    generate.save('checkpoint.json', data)
report = {}
start = time.monotonic()
try:
    library = generate_exercise_library(client,gear,inventory_call=invoke,reasoner_call=invoke,chat_call=invoke,
        semantic_review_call=invoke,planning_calls=(invoke,invoke),mechanics_call=invoke,
        structured_discovery=not broad,base_library=base,max_workers=6,coverage_report=report,
        review_checkpoint_callback=checkpoint if '--offline' not in sys.argv else None)
    for k in ('generationFailures','semanticDiscards'):
        report[k]=library.pop(k,[])
    if '--offline' in sys.argv:
        assert library == generate.read(out/'library.json')
    else:
        generate.save('library.json',library)
    print('Completed',len(library['exerciseDefinitions']),flush=True)
finally:
    if '--offline' not in sys.argv:
        generate.save('library.coverage.json',report)
    print('Elapsed',round(time.monotonic()-start,1),flush=True)
