"""Verify the live update against both sources and list decisions, without model calls."""
import json
from pathlib import Path
from collections import Counter
import sys
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1]))
from exercise_library_generator_pkg.generator import _structured_definition_errors
from exercise_library_generator_pkg.physical_requirements import issues
from exercise_library_generator_pkg.incremental import Update
from workout_generator_pkg.interactive_shell import _load_exercise_library_payload
from workout_generator_pkg.domain_ops import build_exercise_definition_id
from workout_generator_pkg.library_profiles import validate_profile


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


old = load(here.parent / 'exercise_library_2026-10-14_163235.json')
first = here.parent / 'live_20261226_vZClsg'
raw = load(first / 'reviewed.json')
aliases = load(first / 'matches.json')
merged = load(here / 'merged.json')
original = old['exerciseDefinitions']
assert len(original) == 306 and len(raw['exerciseDefinitions']) == 361
# Check the historical receipt against the current physical requirements.
replayed = Update(old, old, aliases).merge(raw)
assert replayed == dict(merged, exerciseDefinitions=[
    r for r in merged['exerciseDefinitions'] if not issues(r, merged)])
result = load(here / 'updated.json')
rows = result['exerciseDefinitions']
assert rows[:len(original)] == original
assert rows[:len(merged['exerciseDefinitions'])] == merged['exerciseDefinitions']
assert len(rows) == len({row['id'] for row in rows}) == len({row['name'].casefold() for row in rows})
assert not any(_structured_definition_errors(row, result) for row in rows)
audit = load(here / 'quality-audit/audit.json')
active = load(here / 'quality-audit/active.json')
holds = {e['id'] for e in audit['entries'] if e['status'] == 'Hold'}
assert len(holds) == 26 and holds == {r['id'] for r in rows if issues(r, result)}
assert len(active['exerciseDefinitions']) == 540
assert Update(active, active).merge(result) == active
assert len(_load_exercise_library_payload(here / 'updated.json')['exerciseDefinitions']) == len(rows)
assert Update(active, active).merge(active) == active
items = {x['id']: x for k in ('equipments','accessoryEquipments') for x in result[k]}
for row in rows[len(original):]:
    bare = {k:v for k,v in row.items() if k != 'planningProfile'}
    assert build_exercise_definition_id(bare) == row['id'], row['name']
    if 'planningProfile' in row:
        validate_profile(row['planningProfile'],row,items)
        assert row['planningProfile']['review'] == 'independent_pass'
def group(row):
    return items.get(row['equipmentId'],{}).get('name','Accessory only')
def counts(rows):
    return Counter(map(group, rows))
sources = [original,raw['exerciseDefinitions'],merged['exerciseDefinitions'],rows]
report = ['# Incremental exercise library', '',
          'Use the [540-exercise library](quality-audit/active.json) for new workouts. The counts below describe the historical run before [quarantine](quality-audit/quarantine.json) and [duplicate review](quality-audit/resolution.json).', '',
          f'All {len(original)} original definitions and IDs were preserved. The first merge added {len(sources[2])-len(original)} entries. The live update added {len(rows)-len(sources[2])} more.', '',
          '| Equipment | Original | Previous live | First merge | Updated |', '|---|---:|---:|---:|---:|']
for label in sorted(counts(rows)):
    report.append('| '+label+' | '+' | '.join(str(counts(s)[label]) for s in sources)+' |')
report += ['| **Total** | '+' | '.join(str(len(s)) for s in sources)+' |','',
           'Counts refer to exercise definitions. Some are equipment or technique variants. Review does not establish that each setup suits a specific user.', '']
for heading, selection in [('New in the live update',rows[len(sources[2]):]),('Added in the first merge',rows[len(original):len(sources[2])])]:
    report.extend(['## '+heading,''])
    for k in sorted(counts(selection)):
        report.extend(['### '+k,'',', '.join(i['name'] for i in selection if group(i)==k),''])
for filename,title in [('merged.coverage.json','First merge'),('reconciliation.json','Final reconciliation')]:
    receipt=load(here / filename)
    report.extend(['## '+title+' review flags',''])
    for item in receipt['needsReview']:
        report.append('- **'+item['name']+'** — '+' '.join(item['reasons']))
    report.append('')
live=load(here/'checkpoint.coverage.json')
report.extend(['## Excluded before publication',''])
for item in live['equipmentFlags']:
    report.append('- **'+item['name']+'** — '+' '.join(item['reasons']))
for reason in live['semanticDiscards']:
    report.append('- '+reason.split(' | independently confirmed')[0])
for row in load(here/'reconciliation.json')['matched']:
    report.append('- **'+row['name']+'** — already covered by '+row['retainedName']+'.')
report.extend(['','## Changed bodyweight estimates in the previous generation','',
               'The original estimates were retained. These percentages are estimates of effective resistance.','',
               '| Movement | Original | Proposed |','|---|---:|---:|'])
receipt=load(here/'merged.coverage.json')
for row in receipt['matched']+receipt['needsReview']:
    change=row.get('changes',{}).get('bodyWeightPercentage')
    if change:
        values=['—' if change[k] is None else str(change[k])+'%' for k in ('retained','proposed')]
        report.append('| '+row['retainedName']+' | '+' | '.join(values)+' |')
(here/'summary.md').write_text('\n'.join(report)+'\n')
print('\n'.join(report[:14]))
