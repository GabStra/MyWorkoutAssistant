import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from exercise_library_generator_pkg.inventory_cache import InventoryCache


def test_discovery_recovers_complete_calls_after_interruption(tmp_path):
    messages = [dict(role='user', content='slots')]
    first = InventoryCache(tmp_path, 'model')
    first.put_draft(first.draft_path(messages, False), dict(response='{"a":0}'))

    def run(cache, fetch, prompt=messages, reasoning=False, required='a'):
        return cache.discovery_call(prompt, reasoning, fetch, validate=lambda raw: required in json.loads(raw))

    def interrupt():
        raise TimeoutError

    assert run(first, lambda: '{"a":1}') == '{"a":1}'
    with pytest.raises(TimeoutError):
        run(first, interrupt, prompt=['next'])

    resumed = InventoryCache(tmp_path, 'model')
    assert run(resumed, lambda: pytest.fail('refetched completed step')) == '{"a":1}'
    assert run(resumed, lambda: '{"a":2}', prompt=['next']) == '{"a":2}'
    assert run(resumed, lambda: '{"a":3}', reasoning=True) == '{"a":3}'
    assert run(InventoryCache(tmp_path, 'other'), lambda: '{"a":4}') == '{"a":4}'
    assert run(resumed, lambda: '{"b":5}', required='b') == '{"b":5}'


@pytest.mark.parametrize('bad', [None, '', '  ', 'broken', '[]', '{}', '{"a":1,"a":2}', '{"a":NaN}', '{"b":1}'])
def test_bad_answers_are_returned_for_retry_but_never_cached(tmp_path, bad):
    cache = InventoryCache(tmp_path, 'model')

    def call(response):
        return cache.discovery_call([], False, lambda: response, validate=lambda raw: 'a' in json.loads(raw))

    assert call(bad) == bad
    assert not list(tmp_path.rglob('*.json'))
    assert call('{"a":1}') == '{"a":1}'


def test_parallel_discovery_does_not_lock_across_fetch(tmp_path):
    cache = InventoryCache(tmp_path, 'model')
    barrier = Barrier(2, timeout=5)

    def call(key):
        def fetch():
            barrier.wait()
            return json.dumps({'key': key})

        return cache.discovery_call([key], False, fetch, validate=lambda raw: True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(call, (1, 2))) == ['{"key": 1}', '{"key": 2}']
    assert [call(1), call(2)] == ['{"key": 1}', '{"key": 2}']
