"""Capture independent physical properties through the configured workout client."""
import hashlib
import json
import time

from workout_generator_pkg.llm_config import build_llm_client, resolve_llm_endpoint
from exercise_library_generator_pkg import movement_identity as identity
from physical_publication import BASE, read

OUT = BASE.parent / 'identity_replay_20261228'


def capture():
    endpoint = resolve_llm_endpoint()
    if (endpoint.base_url, endpoint.model) != ('https://opencode.ai/zen/go/v1', 'deepseek-v4.1-flash'):
        raise ValueError('This benchmark requires DeepSeek V4.1 Flash on OpenCode Go')
    rows = read(BASE/'broader/library.json')['exerciseDefinitions']
    assert rows == read(BASE/'audit-input.json') + read(BASE/'broader/audit-input.json')
    OUT.mkdir(exist_ok=True)
    file = OUT/'identities.json'
    config = dict(model=endpoint.model, provider=endpoint.base_url, schema=identity.SCHEMA,
                  prompt=identity._PROMPT, inputs=hashlib.sha256(json.dumps(rows).encode()).hexdigest())
    data = read(file) if file.exists() else dict(config, readings={}, processed=[], seconds=0)
    if any(data[k] != v for k, v in config.items()):
        raise ValueError('Existing capture used different inputs or schema')
    pending = [row for row in rows if row['id'] not in data['processed']]
    with build_llm_client() as client:
        for i in range(0, len(pending), 40):
            group = pending[i:i+40]
            start = time.monotonic()
            data['readings'].update(identity.collect(group, client, 6))
            data['processed'].extend(r['id'] for r in group)
            data['seconds'] += time.monotonic() - start
            tmp = file.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False))
            tmp.replace(file)
            print(len(data['processed']), len(data['readings']), round(data['seconds']), flush=True)


if __name__ == '__main__':
    from capture_physical import capture as capture_physical
    capture_physical(OUT)
    capture()
