"""Check duplicate peer, status and independently reviewed explanations on identical rows."""
from pathlib import Path
import json

root = Path(__file__).parent
before = root.parent/'events_20261227'
def load(path):
    return json.loads(path.read_text())

changed = []
for cohort in ('previous', 'fresh', 'holdout', 'live'):
    for old,new in zip(load(before/(cohort+'.json')),load(root/(cohort+'.json')),strict=True):
        assert all(old.get(k)==new.get(k) for k in ('id','status','duplicateOf'))
        if old['reasons'] != new['reasons']:
            changed.append((cohort,new['id'],new['reasons']))
assert changed == [(r['group'],r['id'],r['reasons']) for r in load(root/'assessed.json')]
print('All decisions and peer IDs unchanged, explanations reviewed:',len(changed))

def metrics(path):
    # Compare every metric and diagnosis label, excluding the separately checked prose.
    return json.loads(path.read_text(), object_hook=lambda obj: {
        k:v for k,v in obj.items() if k not in ('reasons','note')})
assert metrics(root/'scores.json') == metrics(before/'scores.json')
print('All cohort and aggregate metrics unchanged.')
