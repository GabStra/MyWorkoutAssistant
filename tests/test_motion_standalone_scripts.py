"""Static deployment checks. Do not start a worker or load inference packages."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "exercise_motion_pkg"
WORKER_FILES = (
    "gvhmr_inference.py", "gvhmr_pkl_export.py",
    "gvhmr_warm_worker.py", "warm_worker_retention.py",
)


@pytest.mark.parametrize("filename", (*WORKER_FILES, "gvhmr_prepare.py", "feco_inference.py"))
def test_standalone_script_does_not_require_package(filename):
    tree = ast.parse((PACKAGE / filename).read_bytes())
    # Direct scripts execute the else branch only, including the mounted retention helper.
    for node in tree.body:
        if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "__package__":
            node.body = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not node.level and node.module.split(".")[0] != "exercise_motion_pkg"
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".")[0] != "exercise_motion_pkg" for alias in node.names)
    if filename != "warm_worker_retention.py":
        assert any(isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'"
                   for node in tree.body)


def test_prepare_uses_flat_exporter_before_launch(tmp_path, monkeypatch):
    from exercise_motion_pkg import gvhmr_prepare as historical
    from exercise_motion_pkg.contracts.source_paths import source_names
    from exercise_motion_pkg.reconstruction import gvhmr_prepare as host

    assert historical.PreparedJob is host.PreparedJob
    assert historical.claim is host.claim
    assert historical.start_for_wave is host.start_for_wave
    assert "reconstruction/gvhmr_prepare.py" in source_names("gvhmr_prepare.py")
    request = SimpleNamespace(workspace=tmp_path, reconstruction_docker_image="image",
                              reconstruction_docker_gpus="all", reconstruction_docker_shm_size="8g")
    job = host.PreparedJob(request)
    monkeypatch.setattr(host, "_image_id", lambda image: "id")

    class BeforeLaunch(Exception):
        pass

    def inspect_command(**kwargs):
        assert kwargs["export_script"] == PACKAGE / "gvhmr_pkl_export.py"
        assert kwargs["docker_image"] == "id"
        raise BeforeLaunch

    try:
        with pytest.raises(BeforeLaunch):
            job.start(inspect_command)
    finally:
        job.close()


@pytest.mark.parametrize("launcher", (
    "run_exercise_motion_workout_plan.ps1", "run_motion_wave_linux.py",
    "motion_speed_harness.py", "gvhmr_image_parity.py",
))
def test_warm_worker_launchers_supply_standalone_files(launcher):
    script = (ROOT / "scripts" / launcher).read_text(encoding="utf-8")
    for filename in WORKER_FILES:
        assert f":/worker/{filename}:ro" in script
