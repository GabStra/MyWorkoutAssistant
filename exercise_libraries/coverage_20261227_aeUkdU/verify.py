"""Verify publication gates and load the generated output through the workout consumer."""
from pathlib import Path
import json
from compare_coverage import compare, read
from exercise_library_generator_pkg.incremental import Update
from exercise_library_generator_pkg.physical_requirements import require_supported
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
root = Path(__file__).resolve().parent
base = root.parent/'full_20261227_VkC2By'
scores = compare(base, root)
def save(name, value):
    (root/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def report(folder):
    return read(folder/'library.coverage.json')
a, b = report(root), report(root/'broader')
for prior, current in zip(report(base)['inventoryScopes'],a['inventoryScopes'],strict=True):
    assert prior['mechanicalCoverage'][0]['offeredPlans']==current['mechanicalCoverage'][0]['offeredPlans']
    assert prior['selections'][0]==current['selections'][0]
    for batch in current['mechanicalCoverage']:
        assert batch['outcomes'].keys()==batch['offeredPlans'].keys()
gear = read(root/'equipment.json')
lib = read(root/'broader/library.json')
rows = lib['exerciseDefinitions']
passed, flags = [], []
reviews = a['cueReviews'] | b['cueReviews']
for row,decision in zip(rows,a['execution']+b['execution'],strict=True):
    assert row['id']==decision['id']
    for k in ('setupCue','executionCue'):
        assert row['planningProfile']['inferred'][k].strip() and reviews[row['id']][k]=='ok'
    if decision['status']=='PASS':
        passed.append(row)
    else:
        flags.append(dict(id=row['id'],name=row['name'],status=decision['status'],reasons=decision['reasons']))
save('comparison.json',scores)
save('review.json',flags)
save('execution-passed.json',dict(lib,exerciseDefinitions=passed))
for path in [root/'broader/library.json',root/'execution-passed.json']:
    data=read(path)
    require_supported(data['exerciseDefinitions'],gear)
    check=Update(data,gear,None).publish([])
    assert check['exerciseDefinitions']==data['exerciseDefinitions'] and not check['planningReview']['conflicts']
    loaded=_load_exercise_library_payload(str(path))
    assert [r['id'] for r in loaded['exerciseDefinitions']]==[r['id'] for r in data['exerciseDefinitions']]
for key in ('baseline','candidate'):
    s=scores[key]
    print(key,s['plans']['total'],s['combined'],s['historical'])
print('shared',scores['sharedSetups'],scores['onSharedSetups'])
