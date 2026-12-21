"""Private source fixtures only. No solver process or retained evidence required."""
import hashlib
import os

from exercise_motion_pkg import source_coupled_inference as inference
from exercise_motion_pkg.coupled_solver_execution import python_source_inventory
from scripts import replay_movement_case as replay


def test_flat_restoration_identity_compatibility(tmp_path, monkeypatch):
    monkeypatch.setattr(inference, "PACKAGE_ROOT", tmp_path)
    witness = hashlib.sha256()
    checkpoint = hashlib.sha256(b"input")
    for name, content in [("__init__.py", b""), ("source.py", b"value = 1")]:
        (tmp_path / name).write_bytes(content)
        witness.update(name.encode() + hashlib.sha256(content).digest())
        checkpoint.update(name.encode() + content)
    assert inference.NativeRestorationProbe._producer_digest() == witness.hexdigest()
    assert inference._restoration_source_digest(b"input") == checkpoint.hexdigest()


def test_recursive_producer_and_replay_identity(tmp_path, monkeypatch):
    package = tmp_path / "exercise_motion_pkg"
    (package / "nested").mkdir(parents=True)
    names = ["__init__.py", "leaf.py", "nested/__init__.py", "nested/leaf.py"]
    for name in names:
        (package / name).write_bytes(b"#1")
    (package / "other.js").write_bytes(b"asset")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name in ["replay_movement_case.py", "replay_exercise_motion_fit.py"]:
        (scripts / name).touch()
    monkeypatch.setattr(inference, "PACKAGE_ROOT", package)
    monkeypatch.setattr(replay, "ROOT", tmp_path)
    monkeypatch.setattr(replay, "__file__", str(scripts / "replay_movement_case.py"))
    monkeypatch.chdir(scripts)
    assert [name for name, _ in python_source_inventory(package)] == names

    def identities():
        return (inference.NativeRestorationProbe._producer_digest(),
                inference._restoration_source_digest(b"input"), replay.source_identity())

    witness, checkpoint, hashes = identities()
    assert checkpoint != inference._restoration_source_digest(b"other")
    for name in names:
        path = package / name
        before = path.stat()
        path.write_bytes(b"#2")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        changed_witness, changed_checkpoint, changed_hashes = identities()
        assert changed_witness != witness
        assert changed_checkpoint != checkpoint
        assert changed_hashes == {
            **hashes, f"exercise_motion_pkg/{name}": hashlib.sha256(b"#2").hexdigest()
        }
        path.write_bytes(b"#1")
        assert identities() == (witness, checkpoint, hashes)
