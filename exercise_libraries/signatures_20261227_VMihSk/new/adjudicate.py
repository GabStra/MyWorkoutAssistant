from blind import read,save,root
from hashlib import sha256
a,b=({r['n']:r for r in read(k+'.json')} for k in ('a','b'))
assert a.keys()==b.keys()==set(range(1,74))
assert {i for i in a if a[i]['verdict']!=b[i]['verdict']}=={11,12,16,39,41,54,55,62,73}
# Unordered joint lists do not imply simultaneity (12). A loaded hinge can recruit
# lumbar stabilizers (16). Body-map labels do not separate the lateral head (39).
# Keep ambiguity on pelvic curl, incomplete planes, programming and lever position.
# Explicit rack preparation without a linked rack (54) is a mismatch.
final=a.copy()
for i in [11,16,39,41,55,62,73]:final[i]=b[i]
save('final.json',[final[i] for i in sorted(final)])
(root/'labels.sha256').write_text(sha256((root/'final.json').read_bytes()).hexdigest()+'\n')
