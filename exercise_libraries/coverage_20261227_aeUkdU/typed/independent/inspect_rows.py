from check import *
for i,r in enumerate(rows,1):
 f=r['planningProfile']['inferred']
 if str(i) in sys.argv[1:] or (len(sys.argv)==1 and ('overhead_stability' in f.get('demands',[]) or f.get('support')=='standing_supported')):
  print(i,r['name'],f.get('support'),f.get('laterality'),','.join(f.get('demands',[])),r['muscleGroups'])
  if len(sys.argv)>1:print(f['setupCue'],f['executionCue'],f.get('jointAction'))
