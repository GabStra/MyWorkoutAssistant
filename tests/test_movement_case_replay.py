import json

import pytest

from scripts.replay_movement_case import coupled_vector, replay


def test_partial_vector_explicitly_marks_every_missing_check():
    vector = coupled_vector({'checks': {'contacts': False, 'anatomy': True}}, cyclic=True)
    assert len(vector) == 25
    assert vector['contacts'] is False
    assert vector['anatomy'] is True
    assert vector['loopSeam'] is None
    assert sum(value is None for value in vector.values()) == 23


def test_passthrough_is_rejected_with_durable_failure_and_no_overwrite(tmp_path):
    capture = tmp_path / 'capture.json'
    capture.write_text(json.dumps({'payload': {'frames': []}}))
    out = tmp_path / 'result'
    result = replay(capture, out)
    assert result['passed'] is False
    assert result['validationCompleted'] is False
    assert len(result['unavailableChecks']) == 25
    assert 'passthrough refused' in result['exception']
    saved = (out / 'result.json').read_bytes()
    with pytest.raises(FileExistsError):
        replay(capture, out)
    assert (out / 'result.json').read_bytes() == saved
