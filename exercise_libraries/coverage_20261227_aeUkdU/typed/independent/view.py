import json,sys,pathlib
p=pathlib.Path(__file__).parent
for r in json.loads((p/(sys.argv[1]+'.json')).read_text())[int(sys.argv[2]):int(sys.argv[3])]:
 print(r['n'],r['name'],r['tracking'],','.join(r['accessories']),','.join(r['primaryMuscles']),r.get('laterality',''),','.join(r.get('demands',[])))
 print(r['setupCue'],r['executionCue'],r.get('jointAction','-'))
