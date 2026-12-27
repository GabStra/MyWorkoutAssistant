from blind import *
import sys
for r in read('blind.json'):
 if str(r['n']) in sys.argv or 'all' in sys.argv:
  print(r['n'],r['name'],r['accessories'],r['tracking'],r['percentage'],r.get('laterality'),r.get('preparation'),r.get('bench'),r['primaryMuscles'])
  print(r['setupCue'],r['executionCue'],r.get('jointAction'))
