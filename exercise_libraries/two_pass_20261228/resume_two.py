"""Resume pass two from attempt1 checkpoint without restarting discovery or prior reviews."""
import sys, json, time, threading, shutil, httpx
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from exercise_library_generator_pkg import generator as g
from exercise_library_generator_pkg import planning_profiles as pp
from workout_generator_pkg.llm_config import resolve_llm_endpoint

folder = Path(__file__).parent.resolve()
root = folder / 'two'
attempt1 = root / 'attempt1'
attempt1.mkdir(exist_ok=True)
for name in ('checkpoint.json', 'checkpoint.coverage.json', 'stats.json', 'run.log'):
    src = root / name
    dst = attempt1 / name
    if src.exists() and not dst.exists():
        shutil.copy2(src, dst)

response = pp._response
def retry(*args, **kwargs):
    for attempt in range(5):
        try:
            return response(*args, **kwargs)
        except ValueError as exc:
            msg = str(exc)
            if attempt == 4 or not any(k in msg for k in ('Planning review must cover', 'Duplicate planning response key')):
                raise
            print(f'Retrying malformed planning slots ({msg})', flush=True)
pp._response = retry

e = resolve_llm_endpoint()
assert (e.base_url, e.model) == ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash')
gear = json.loads((folder / 'equipment.json').read_text())
assert not (root / 'library.json').exists()
metrics = json.loads((root / 'stats.json').read_text())

base = folder / 'one/library.json'
assert base.exists()
prior = json.loads(base.read_text())
assert all(prior[k] == gear[k] for k in gear)

sys.argv = [
    'exercise_library_generator.py',
    '--base-library', str(base),
    '--equipment-file', str(folder / 'equipment.json'),
    '--skip-capabilities',
    '--structured-discovery',
    '--output-file', str(root / 'library.json'),
    '--review-checkpoint-file', str(root / 'checkpoint.json'),
    '--inventory-cache-dir', str(root / 'cache'),
    '--max-workers', '7',
    '--audit-passes', '1',
    '--resume-planning-from', str(attempt1 / 'checkpoint.json'),
]

send = httpx.Client.send
save = g._save_library_atomic
lock = threading.Lock()
calls = Counter(metrics['prompts'])
statuses = Counter(metrics['statuses'])
start = time.monotonic() - metrics['seconds']

def elapsed():
    return round(time.monotonic() - start, 3)

def measured(self, request, *args, **kwargs):
    if not request.url.path.endswith('/chat/completions'):
        return send(self, request, *args, **kwargs)
    data = json.loads(request.content)
    assert str(request.url).startswith(e.base_url + '/') and data['model'] == e.model
    prompt = str(data['messages'][0]['content'])[:48]
    with lock:
        calls[prompt] += 1
        i = sum(calls.values())
        if i % 50 == 0:
            print('Requests', i, 'seconds', elapsed(), flush=True)
    t = elapsed()
    status = 'error'
    try:
        result = send(self, request, *args, **kwargs)
        status = result.status_code
        return result
    finally:
        with lock:
            statuses[str(status)] += 1
            with (root / 'requests.jsonl').open('a') as f:
                print(json.dumps(dict(i=i, prompt=prompt, start=t, end=elapsed(), status=status)), file=f)

best = 0
def snapshot(payload, path):
    global best
    result = save(payload, path)
    if Path(path).name == 'checkpoint.json':
        if payload.get('discoverySnapshot') and not (root / 'selection.json').exists():
            save(payload['discoverySnapshot'], root / 'selection.json')
        if payload.get('sourceExerciseDefinitions') and payload.get('reviewStatus') == 'PENDING':
            save(payload, root / 'source.json')
        rows = payload.get('exerciseDefinitions', [])
        count = sum(bool((r.get('planningProfile') or {}).get('inferred')) for r in rows)
        if count and count >= best and payload.get('reviewStatus') == 'PENDING':
            best = count
            save(payload, root / 'planning.json')
    return result

try:
    with patch.object(httpx.Client, 'send', measured), patch.object(g, '_save_library_atomic', snapshot):
        g.main()
finally:
    save(dict(seconds=elapsed(), requests=sum(calls.values()), prompts=calls, statuses=statuses,
              model=e.model, provider=e.base_url, argv=sys.argv), root / 'stats.json')
