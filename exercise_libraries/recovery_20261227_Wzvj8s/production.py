"""Replay the fresh production caller with exact original responses plus trace evidence."""
from observe import *
from exercise_library_generator_pkg.generator import generate_exercise_library
fresh=out.parent/'generalization_20261227_WtAeEw'
report={}
def invoke(client,messages,*args,**kwargs):
    if messages[0]['content'].startswith(PREFIX):return call(messages)
    if messages[0]['content'].startswith((movement_trace._READ,movement_trace._VERIFY)):
        return trace(messages)
    return (fresh/'cache'/digest([model,messages])).read_text()
lib=generate_exercise_library(object(),generate.read(fresh/'equipment.json'),generate.read(fresh/'settings.json')['request'],
    inventory_call=invoke,reasoner_call=invoke,chat_call=invoke,semantic_review_call=invoke,planning_calls=(invoke,invoke),
    mechanics_call=invoke,use_catalogue=False,audit_passes=0,structured_discovery=False,max_workers=7,coverage_report=report)
assert lib==generate.read(fresh/'library.json')
generate.save('fresh-execution.json',report['execution'])
if '--verify' in sys.argv:assert report['catalogueReview']==generate.read(out/'fresh.json')
print('Production definitions and catalogue decisions verified',len(report['catalogueReview']))
