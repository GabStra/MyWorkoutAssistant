import json,pathlib,sys
d=pathlib.Path(__file__).parent
j=json.load((d/'broader/library.json').open())
ok={r['id'] for r in json.load((d/'audit-passed.json').open())['exerciseDefinitions']}
items={x['id']:x['name'] for k in ('equipments','accessoryEquipments') for x in j[k]}
for i,r in enumerate(j['exerciseDefinitions']):
 if r['id'] not in ok:continue
 a=r['planningProfile']['inferred']
 if len(sys.argv)>1 and str(i) in sys.argv[1:]:print(i,r['name'],items.get(r['equipmentId']),[items[x] for x in r['requiredAccessoryEquipmentIds']],a.get('setupCue'),a.get('executionCue'))
 elif len(sys.argv)==1: print(i,r['name'], '*' if not(a.get('setupCue') and a.get('executionCue')) else '')
