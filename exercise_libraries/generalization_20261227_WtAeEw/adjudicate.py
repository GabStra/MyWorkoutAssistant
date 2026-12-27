from blind import read,save,project
from collections import Counter
a,b=({r['n']:r for r in read(k+'.json')} for k in ('a','b'))
assert a.keys()==b.keys()==set(range(1,86))
assert list(project(read('library.json')))==read('blind.json')
print(Counter((a[i]['verdict'],b[i]['verdict']) for i in a))
final=a.copy()
def set_label(i,category,reason):
    verdict={'none':'ok','uncertain':'uncertain'}.get(category,'issue')
    final[i]=dict(n=i,verdict=verdict,category=category,reason=reason,duplicateOf=None)
# Apply the previous audit's convention for standing_supported alone.
for i in [33,34,38,39,42,55,79]:
    set_label(i,'none','The free-standing task is feasible. A standing support tag alone does not establish a separate hardware requirement.')
for i in [11,63]:final[i]=b[i]
set_label(20,'uncertain','An unusually narrow back-rack grip depends on shoulder mobility and bar position.')
set_label(32,'equipment','Setup expressly needs below-knee rack pins. The linked rack declares only racked bar support, not adjustable safety pins.')
set_label(41,'uncertain','A seated row is plausible with the rope. Foot bracing and the handle configuration are unspecified and the lumbar target may be stabilization.')
set_label(78,'none','Knee bend can vary with foot placement without changing the supine hip extension task.')
set_label(82,'none','An isometric plank can maintain extended hips and trunk while the abdominals prevent sagging.')
set_label(85,'uncertain','The 30% estimate needs justification given only light optional support. No measured load is available.')
assert all(i in (11,20,38,39,42,78,82,85) for i in a if a[i]['verdict']!=b[i]['verdict'])
save('final.json',[final[i] for i in sorted(final)])
print(Counter(v['verdict'] for v in final.values()))
