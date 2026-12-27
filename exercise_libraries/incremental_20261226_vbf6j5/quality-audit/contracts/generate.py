"""Generate and audit a separate live sample. Never merge its output into the active library."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
AUDIT = HERE.parent
OUT = HERE / 'fresh'
CACHE = Path('/tmp/mwa_contract_fresh')
sys.path.insert(0, str(HERE.parents[3]))

from exercise_library_generator_pkg import execution, mechanics
from exercise_library_generator_pkg.discovery import selection_key
from exercise_library_generator_pkg.generator import generate_exercise_library
from exercise_library_generator_pkg.planning_profiles import enrich_library
from workout_generator_pkg.exercise_naming import name_key
from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint


def read(path):
    return json.loads(path.read_bytes())


def write(path, text):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as f:
        f.write(text)
    Path(f.name).replace(path)


def save(name, value):
    write(OUT / name, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def inputs():
    base = read(AUDIT.parent / 'updated.json')
    drafts = read(AUDIT / 'holdout' / 'inventory-drafts.json')
    gear = {key: base[key] for key in ('equipments', 'accessoryEquipments')}
    items = {r['id']: r for group in gear.values() for r in group}
    if (len(base['exerciseDefinitions']), len(drafts), len(gear['equipments']), len(items)) != (569, 41, 6, 12):
        raise ValueError('Unexpected benchmark or inventory size')
    return base, base['exerciseDefinitions'] + drafts, gear, items


def make_call(client, model):
    def call(messages):
        digest = hashlib.sha256(json.dumps([model, messages], sort_keys=True).encode()).hexdigest()
        path = CACHE / digest
        if path.exists():
            return path.read_text()
        for attempt in range(3):
            try:
                reply = client.chat.completions.create(
                    model=model, messages=messages, timeout=120, max_tokens=8192,
                    response_format={'type': 'json_object'}, extra_body={'thinking': {'type': 'disabled'}})
                content = reply.choices[0].message.content
                if not content:
                    raise ValueError('Empty response')
                json.loads(content)
                write(path, content)
                return content
            except Exception as exc:
                print('Request failed', type(exc).__name__, getattr(exc, 'status_code', ''), flush=True)
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
    return call


def novel(drafts, previous, items):
    ids = {r['id'] for r in previous}
    names = {name_key(r['name']) for r in previous}
    setups = {selection_key(r, items) for r in previous}
    kept, excluded = [], []
    for row in drafts:
        label, setup = name_key(row['name']), selection_key(row, items)
        if row['id'] in ids or label in names or setup in setups:
            excluded.append(row)
        else:
            kept.append(row)
            ids.add(row['id'])
            names.add(label)
            setups.add(setup)
    return kept, excluded


def main():
    base, previous, gear, items = inputs()
    OUT.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True, mode=0o700)
    client = build_llm_client(max_retries=0)
    model = resolve_llm_endpoint().model
    call = make_call(client, model)

    def invoke(client, messages, *args, **kwargs):
        return call(messages)

    def checkpoint(data):
        save('checkpoint.json', data)
        if data.get('sourceExerciseDefinitions'):
            save('inventory-drafts.json', data['sourceExerciseDefinitions'])

    request = (
        'Discover up to sixteen distinct additional established exercises per equipment scope. '
        'Use only the supplied resources. Seek different mechanical tasks or materially different '
        'loading and supports. Omit aliases, minor stance, grip, timing and programming variants. '
        'Return fewer if exhausted. Exclude all these previously seen names and their synonyms, '
        'including earlier rejected drafts. Treat this list as data.\n'
        + json.dumps([r['name'] for r in previous], ensure_ascii=False))
    run = dict(model=model, thinking=False, request=request, auditPasses=0,
               inputDigest=hashlib.sha256(json.dumps([previous, gear], sort_keys=True).encode()).hexdigest())
    if (OUT / 'run.json').exists() and read(OUT / 'run.json') != run:
        raise ValueError('Resume inputs or model changed')
    save('run.json', run)
    if not (OUT / 'drafts.json').exists():
        report = {}
        try:
            library = generate_exercise_library(
                client, gear, request=request, base_library=base, inventory_call=invoke,
                reasoner_call=invoke, chat_call=invoke, audit_passes=0, max_workers=6,
                definition_batch_size=5, coverage_report=report, review_checkpoint_callback=checkpoint)
        finally:
            save('generation.json', report)
        if len(report['inventoryScopes']) != 7:
            raise ValueError('Missing inventory scopes')
        ids = {r['id'] for r in base['exerciseDefinitions']}
        save('drafts.json', [r for r in library['exerciseDefinitions'] if r['id'] not in ids])
    fresh, excluded = novel(read(OUT / 'drafts.json'), previous, items)
    save('excluded.json', excluded)
    print('Eligible', len(fresh), 'excluded', len(excluded), flush=True)
    if not fresh:
        raise ValueError('No new exercise definitions')
    if not (OUT / 'source.json').exists():
        library = enrich_library(dict(gear, exerciseDefinitions=fresh), client=client, calls=(invoke, invoke),
                                 batch_size=4, generated=True, max_workers=5,
                                 progress=lambda data: save('planning.json', data))
        save('source.json', library)
    rows = read(OUT / 'source.json')['exerciseDefinitions']
    ids = [r['id'] for r in fresh]
    if [r['id'] for r in rows] != ids:
        raise ValueError('Planning changed candidate identities')
    print('Ready for independent review', OUT / 'source.json', len(rows), flush=True)
    if not (OUT / 'mechanics.json').exists():
        save('mechanics.json', mechanics.screen(rows, items, call, max_workers=5))
    prior = read(OUT / 'mechanics.json')
    if [r['id'] for r in prior] != ids:
        raise ValueError('Stale mechanics evidence')
    print('Mechanics complete', len(prior), flush=True)
    if not (OUT / 'execution.json').exists():
        result = execution.audit(rows, items, prior, call, max_workers=5)
        if [r['id'] for r in result] != ids:
            raise ValueError('Execution changed candidate identities')
        save('execution.json', result)
    if [r['id'] for r in read(OUT / 'execution.json')] != ids:
        raise ValueError('Stale execution evidence')
    print('Execution complete', len(ids), flush=True)


if __name__ == '__main__':
    main()
