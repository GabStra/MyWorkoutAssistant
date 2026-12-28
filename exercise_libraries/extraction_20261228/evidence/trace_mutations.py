from pathlib import Path
from unittest.mock import patch
from collections import Counter
import json
from copy import deepcopy
from jsonschema import Draft202012Validator
from exercise_library_generator_pkg import movement_trace as mt
from workout_generator_pkg.api_client import StructuredResponseError

cache=Path('exercise_libraries/extraction_20261228/cache/drafts')
reader=mt.TraceReader(None)
traces=[]
for path in cache.glob('*.json'):
 for r in json.loads(path.read_text())['candidates']:
  if mt._valid_trace(r,legacy=False) and 'role' in r['phases'][0]:
   traces.append(r)
print('saved traces',len(traces))
results=Counter()
schema=Draft202012Validator(reader.schema)
for i,r in enumerate(traces):
 for mutation in ('setup','path','overlap'):
  first=deepcopy(r)
  p=first['phases'][i%len(first['phases'])]
  if mutation=='setup':
   answer={'elbows':first.pop('elbows')}
  elif mutation=='path':
   answer={'path':p['path']}
   p['path']=next(k for k,(actors,_) in mt.PATHS.items() if first['actor'] not in actors)
  elif p['drivers']:
   p['braces'].append(p['drivers'][0])
   answer={'roles':{p['drivers'][0]:'driver'}}
  else:
   continue
  def submit(client,messages,*,output_schema,**kw):
   if output_schema is reader.schema:
    problem=next(schema.iter_errors(first),None)
    if problem:
     e=StructuredResponseError(json.dumps(first),problem)
     e.diagnostics={}
     raise e
    return json.dumps(first),None,None
   assert output_schema is not reader.exclusive
   assert output_schema['properties'].keys()==answer.keys()
   Draft202012Validator(output_schema).validate(answer)
   return json.dumps(answer),None,None
  with patch('workout_generator_pkg.api_client.call_model',submit) as m:
   new=reader.read(dict(setupCue='Start',executionCue='Work'))
  assert new==r,(mutation,new,r)
  results[mutation]+=1
print(results)
