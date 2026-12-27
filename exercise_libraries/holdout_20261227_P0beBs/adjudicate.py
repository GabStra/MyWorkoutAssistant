from compare_reviews import a,b,rows,save
from blind import root
from hashlib import sha256
assert {i for i in rows if a[i]['verdict']!=b[i]['verdict']}=={3,12,39,73}
# Keep the metadata errors in the two dips and floor support case.
# Both legs contribute during cycling, consistent with prior bilateral labels.
final=a.copy()
for i in [3,12,38,39,73]:final[i]=b[i]
save('final.json',[final[i] for i in sorted(rows)])
(root/'labels.sha256').write_text(sha256((root/'final.json').read_bytes()).hexdigest()+'\n')
