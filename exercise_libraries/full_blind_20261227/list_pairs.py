from prepare import read,root
import sys
a,b=[read(root/'overlap'/(g+'.json')) for g in ('current','prior')]
if len(sys.argv)==1:
 for gear in dict.fromkeys(x['primary'] for x in a):
    print('\n',gear)
    for group in (a,b):print(' | '.join(str(x['n'])+' '+x['name'].replace((gear or '~~~')+' ','') for x in group if x['primary']==gear))
else:
 for pair in sys.argv[1:]:
    for group,k in zip((a,b),pair.split('/')):
        r=next(x for x in group if x['n']==int(k));print(r['n'],r['name'],*r['accessories'],r['setupCue'],r['executionCue'])
