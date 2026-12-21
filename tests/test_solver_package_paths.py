"""Supervisor paths and provenance after moving solver implementations."""
import hashlib
from pathlib import Path
import pickle
from time import monotonic
from types import SimpleNamespace

import numpy as np

from exercise_motion_pkg import coupled_solver_execution as execution
from exercise_motion_pkg import source_coupled_inference as inference


def test_solver_supervisors_use_checkout_root_and_historical_worker(tmp_path, monkeypatch):
    launched = []

    def record(command, *, directory, deadline, cwd):
        launched.append((command, cwd))
        return "deadline", None

    monkeypatch.setattr(execution, "run_owned_process", record)
    monkeypatch.setenv("EXERCISE_MOTION_SOLVER_CACHE", "off")
    monkeypatch.chdir(tmp_path)
    contract = SimpleNamespace(initial=np.zeros(2), bounds=np.ones(2))
    execution.supervise_contract_profile(contract, tmp_path / "profile", 1.0, ["profile"])
    execution.supervise_observed_solve(
        SimpleNamespace(project=None, cache=None, regions=[{"sourceVideoSha256": "fixture"}]), contract.initial, contract.bounds,
        monotonic() + 1.0, 2, tmp_path / "observed",
    )
    assert [cwd for _, cwd in launched] == [str(Path(__file__).resolve().parents[1])] * 2
    assert launched[1][0][1:3] == ["-m", "exercise_motion_pkg.coupled_solver_worker"]


def test_conic_snapshot_preserves_sibling_domains_and_assets(tmp_path, monkeypatch):
    package = Path(__file__).resolve().parents[1] / "exercise_motion_pkg"
    assert execution.PACKAGE_ROOT == inference.PACKAGE_ROOT == package
    fixture = tmp_path / "exercise_motion_pkg"
    files = ("__init__.py", "assets/fixture.js", "contracts/policy.py",
             "coupled_solver_execution.py", "fitting/optimization/coupled_solver_execution.py")
    for name in files:
        path = fixture / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture")
    monkeypatch.setattr(execution, "PACKAGE_ROOT", fixture)
    monkeypatch.setattr(execution, "run_owned_process", lambda *args, **kwargs: ("deadline", None))
    directory = tmp_path / "trial"
    assert execution.supervise_source_conic(
        None, None, None, directory=directory, runtime=tmp_path, seconds=1, memory_limit_bytes=1024,
    ) is None
    snapshot = directory / "producer-snapshot" / "exercise_motion_pkg"
    request = pickle.loads((directory / "request.pkl").read_bytes())
    assert request["snapshot_hashes"] == {
        name: hashlib.sha256((fixture / name).read_bytes()).hexdigest() for name in files
    }
    assert execution._source_conic_snapshot_hashes(snapshot) == request["snapshot_hashes"]
    (snapshot / "assets/fixture.js").write_text("# changed")
    assert execution._source_conic_snapshot_hashes(snapshot) != request["snapshot_hashes"]
