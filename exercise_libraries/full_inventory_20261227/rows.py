from audit.check import read
import sys
a=read('one')+(read('two') if __import__('pathlib').Path('audit/two.json').exists() else [])
for k in sys.argv[1:]:
 x=a[int(k)-1];print(k,x['name'],x['primaryMuscles'],x.get('support'),x['setupCue'],x['executionCue'])
