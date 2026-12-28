from audit.check import read
import sys
for d in read('disputes'):
 x=d['row'];n=x['n']
 if sys.argv[1:] and not int(sys.argv[1])<=n<=int(sys.argv[2]):continue
 print(n,x['name'],*[s['verdict'][0]+s['category'][:3]+str(s['duplicateOf'] or '')+' '+s['reason'][:95] for s in (d['a'],d['b'])])
