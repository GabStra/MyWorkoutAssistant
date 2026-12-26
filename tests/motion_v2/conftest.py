import pytest

from exercise_motion_v2 import resources


@pytest.fixture(autouse=True)
def _private_card_locks(monkeypatch, tmp_path):
    """Tests never wait for, or block, a real run's cards."""
    monkeypatch.setattr(resources, "LOCK_DIR", tmp_path)
