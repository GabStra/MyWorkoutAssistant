"""Offline exercise generation replay up to the advisory library review."""
import json
from collections import Counter
from pathlib import Path
from plan_generate import digest
from exercise_library_generator_pkg.generator import generate_exercise_library

OUT = Path(__file__).resolve().parent
SOURCES = {'fresh': 'generalization_20261227_WtAeEw', 'holdout': 'holdout_20261227_P0beBs',
           'live': 'adjudication_20261227_WmkuFM/live'}


def replay(base):
    def read(name):
        return json.loads((base / (name + '.json')).read_text())

    settings, report, calls = read('settings'), {}, []

    def cached(client, messages, *args, **kwargs):
        key = digest([settings['model'], messages])
        reply = (base / 'cache' / key).read_text()
        payload = json.dumps(messages, ensure_ascii=False, separators=(',', ':')).encode()
        calls.append((key, len(payload), len(reply.encode())))
        return reply

    # mechanics_call is advisory and measured in replay.py, after publication gates.
    library = generate_exercise_library(
        object(), read('equipment'), settings['request'], inventory_call=cached,
        reasoner_call=cached, chat_call=cached, semantic_review_call=cached,
        planning_calls=(cached, cached), use_catalogue=False, audit_passes=0,
        structured_discovery=False, max_workers=7, coverage_report=report,
        review_checkpoint_callback=lambda _: None)
    rows = library['exerciseDefinitions']
    assert rows == read('library')['exerciseDefinitions'], base
    saved = read('report')
    for field in ('selected', 'published', 'semanticDiscards', 'unresolved', 'generationFailures'):
        assert report[field] == saved[field], (base, field)
    equipment = {e['id']: e['name'] for e in library['equipments']}
    accessories = equipment | {e['id']: e['name'] for e in library['accessoryEquipments']}
    families, primary, props = Counter(), Counter(), Counter()
    for row in rows:
        profile = row['planningProfile']
        family = profile['sourced'].get('family') or profile['inferred'].get('family')
        families[' '.join(family.lower().replace('_', ' ').split()) if family else 'unspecified'] += 1
        primary[equipment[row['equipmentId']] if row.get('equipmentId') else 'no primary'] += 1
        props.update(accessories[k] for k in row.get('requiredAccessoryEquipmentIds', []))
    return dict(model=settings['model'], definitionsDigest=digest(rows),
                requests=len(calls), uniqueRequests=len({key for key, _, _ in calls}),
                requestBytes=sum(size for _, size, _ in calls), responseBytes=sum(size for _, _, size in calls),
                selected=len(report['selected']), published=len(rows), unresolved=len(report['unresolved']),
                semanticDiscards=len(report['semanticDiscards']), generationFailures=len(report['generationFailures']),
                families=families, primaryEquipment=primary, accessories=props)


if __name__ == '__main__':
    data = {group: replay(OUT.parent / folder) for group, folder in SOURCES.items()}
    path = OUT / 'generation.json'
    if path.exists():
        assert data == json.loads(path.read_text())
    else:
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
    for group, summary in data.items():
        print(group, summary['published'], summary['requests'])
