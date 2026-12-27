from pathlib import Path
from consistency import generate,read,save,REFERENCE,digest,mechanics,execution,catalogue_review,decisions
root=Path(__file__).parent
library=read(REFERENCE/'library.json')
model=read(REFERENCE/'settings.json')['model']
generate.CACHE=root/'cache'
def call(messages):
 if not (REFERENCE/'cache'/digest([model,messages])).exists():return (root.parent/'semantic_20261227/cache'/digest([model,messages])).read_text()
 return (REFERENCE/'cache'/digest([model,messages])).read_text()
rows=library['exerciseDefinitions']
items={x['id']:x for k in ('equipments','accessoryEquipments') for x in library[k]}
report=read(REFERENCE/'report.json')
print(len(rows),len(report['execution']),len(report['catalogueReview']))
source=report['mechanics']
prior=report['execution']
after=decisions(rows,catalogue_review.audit(rows,items,prior,call,7,sources=source))
labels={r['id']:r for r in read(REFERENCE/'audit.json')}
changes=[]
for a,b in zip(report['catalogueReview'],after,strict=True):
 assert a['id']==b['id']
 l=labels[b['id']]
 if a['reasons']!=b['reasons']:
  changes.append(dict(n=l['n'],name=l['name'],expected=l['label']['verdict'],old=a['status'],new=b['status'],reasons=b['reasons']))
save(root/'batch-results.json',after)
save(root/'batch.json',changes)
for c in changes:print(c['n'],c['expected'],c['old'],c['new'],c['reasons'][-1:] )
