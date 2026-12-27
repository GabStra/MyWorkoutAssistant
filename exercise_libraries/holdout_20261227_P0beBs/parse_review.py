from blind import read,save,root
from plan_generate import digest
from exercise_library_generator_pkg import catalogue_review as review
import json
from collections import defaultdict, Counter
model=read('settings.json')['model']
rows=read('library.json')['exerciseDefinitions']
report=read('report.json')
calls=defaultdict(list)
def invoke(messages):
    data=json.loads(messages[1]['content'])
    response=(root/'cache'/digest([model,messages])).read_text()
    for key,v in data['slots'].items():
        name=v.get('name') or v.get('record',{}).get('name')
        calls[name].append(dict(slot=key,response=json.loads(response)))
    return response
results=review.consistency(rows,invoke,7,False)
miss={}
for r,d in zip(rows,report['catalogueReview'],strict=True):
 if 'Incomplete field consistency review.' not in d['reasons']:continue
 assert d['consistency']==results[r['id']]
 miss[r['name']]=calls[r['name']]
 print(r['name'],str(miss[r['name']][-1]['response'])[:105])
save('missing_fields.json',miss)
print(len(miss))
