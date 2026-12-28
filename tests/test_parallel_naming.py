import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from exercise_library_generator_pkg.structured_discovery import NAME, _ask, discover_scope
from test_catalogue_discovery import gear


def test_parallel_names_overlap_and_commit_in_serial_order():
    equipment = dict(equipments=[gear('x', 'DUMBBELL')], accessoryEquipments=[])
    second = Event()

    def run(submit=None):
        def invoke(messages):
            data = json.loads(messages[-1]['content'])
            if 'options' in data:
                return json.dumps(dict(selected=list(data['options'])[:12]))
            assert messages[0]['content'] == NAME
            if submit:
                if 'P0' in data['slots']:
                    assert second.wait(5), 'second batch must run before the first finishes'
                else:
                    second.set()
            # Malformed labels still undergo normal rendering validation.
            return json.dumps(dict.fromkeys(data['slots']))

        receipt = {'rejected': []}
        assert discover_scope(equipment, {'x'}, '', '', [], invoke, receipt, submit=submit) == []
        return receipt

    serial = run()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert run(pool.submit) == serial
    assert second.is_set()
    assert len(serial['compiledPlans']) == 12


def test_checked_requests_only_reuse_exact_keys_and_escalate_retries():
    attempts = []

    def invoke(messages):
        pytest.fail('checked requests must use the validated cache path')

    def checked(messages, validate, disputed):
        attempts.append(disputed)
        assert not validate('{"P0":1,"P0":2}')
        assert not validate('{"P0":1,"extra":2}')
        assert not validate('{"P1":1}')
        assert not validate('not-json')
        assert validate('{"P0":1,"optional":2}')
        return '{}' if len(attempts) == 1 else '{"P0":1}'

    invoke.checked = checked
    for disputed in (False, True):
        assert _ask(invoke, NAME, {}, ['P0'], optional=['optional'], disputed=disputed) == {'P0': 1}
    assert attempts == [False, True, True]
