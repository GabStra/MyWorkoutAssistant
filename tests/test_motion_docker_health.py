import json
import subprocess
from unittest.mock import Mock
from uuid import uuid4

import pytest

from exercise_motion_pkg import docker_health, reconstruction_runner


def test_docker_timeout_before_launch(tmp_path, monkeypatch):
    diagnostic = tmp_path / "failure.json"
    monkeypatch.setenv("EXERCISE_MOTION_RUNTIME_ERROR", str(diagnostic))
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("docker", 10)))
    launch = Mock()
    monkeypatch.setattr(subprocess, "Popen", launch)
    with pytest.raises(docker_health.DockerUnavailable, match="did not respond"):
        reconstruction_runner.run_reconstruction_process(
            ["docker", "run"], cwd=str(tmp_path), stdout=None, stderr=None,
            timeout_seconds=1200, docker_container_name="test")
    launch.assert_not_called()
    assert json.loads(diagnostic.read_text())["stage"] == "reconstruction"


def test_docker_failure_survives_candidate_catch_and_reaches_mcp(tmp_path, monkeypatch):
    import workout_movement_jobs as jobs
    job = str(uuid4())
    folder = tmp_path / job
    folder.mkdir()
    monkeypatch.setattr(jobs, "JOBS", tmp_path)
    jobs.write(folder / "job.json", dict(job_id=job, exercises=[], only_exercise_id=None))
    jobs.write(folder / "status.json", dict(status="starting", attempt="test"))
    monkeypatch.setattr(docker_health, "docker_probe", Mock(side_effect=docker_health.DockerUnavailable("engine stopped")))
    monkeypatch.setattr(reconstruction_runner.time, "sleep", lambda _: None)
    worker = Mock()
    worker.wait.side_effect = [subprocess.TimeoutExpired("docker", 30), 1]
    worker.poll.return_value = None

    def simulate(args, **kwargs):
        if args[0] == "docker":
            assert args == ["docker", "rm", "-f", "owned"]
            return subprocess.CompletedProcess(args, 0)
        monkeypatch.setenv("EXERCISE_MOTION_RUNTIME_ERROR", kwargs["env"]["EXERCISE_MOTION_RUNTIME_ERROR"])
        with pytest.raises(docker_health.DockerUnavailable):
            reconstruction_runner.wait_for_container(worker, "owned", 1200)
        assert jobs.status(job)["error"] == "engine stopped"
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", simulate)
    jobs.run(job)
    worker.kill.assert_called_once()
    state = jobs.status(job)
    assert (state["status"], state["stage"], state["error"]) == ("failed", "reconstruction", "engine stopped")


def test_docker_auto_removed_at_probe_is_not_a_failure(monkeypatch):
    worker = Mock(returncode=0)
    worker.wait.side_effect = subprocess.TimeoutExpired("docker", 30)
    worker.poll.return_value = 0
    monkeypatch.setattr(docker_health, "docker_probe", Mock(side_effect=docker_health.DockerUnavailable("removed")))
    assert reconstruction_runner.wait_for_container(worker, "done", 1200) == 0
    worker.kill.assert_not_called()


def test_slow_container_creation_waits_while_engine_is_healthy(monkeypatch):
    worker = Mock(returncode=0)
    worker.wait.side_effect = [subprocess.TimeoutExpired('docker', 30), 0]
    worker.poll.return_value = None
    calls = []
    def probe(*args, **kwargs):
        calls.append(args[0])
        if args[0] == 'inspect':
            raise docker_health.DockerUnavailable('Docker inspect failed: no such object: owned')
        assert args[0] == 'version'
        return '29.1.3'
    monkeypatch.setattr(docker_health, 'docker_probe', probe)
    assert reconstruction_runner.wait_for_container(worker, 'owned', 1200) == 0
    assert calls == ['inspect', 'version']
    worker.kill.assert_not_called()


@pytest.mark.parametrize('startup_state', ['created', 'restarting'])
def test_created_container_gets_bounded_startup_grace(monkeypatch, startup_state):
    worker = Mock(returncode=0)
    worker.wait.side_effect = [subprocess.TimeoutExpired('docker', 30), 0]
    worker.poll.return_value = None
    calls = []
    def probe(*args, **kwargs):
        calls.append(args[0])
        return startup_state if args[0] == 'inspect' else '29.1.3'
    monkeypatch.setattr(docker_health, 'docker_probe', probe)
    assert reconstruction_runner.wait_for_container(worker, 'owned', 1200) == 0
    assert calls == ['inspect', 'version']


def test_exited_container_is_not_given_startup_grace(monkeypatch):
    worker = Mock()
    worker.wait.side_effect = [subprocess.TimeoutExpired('docker', 30), 1]
    worker.poll.return_value = None
    monkeypatch.setattr(docker_health, 'docker_probe', lambda *args, **kwargs: 'exited')
    monkeypatch.setattr(reconstruction_runner.time, 'sleep', lambda _: None)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess(a, 0))
    with pytest.raises(docker_health.DockerUnavailable, match='is exited'):
        reconstruction_runner.wait_for_container(worker, 'owned', 1200)
    worker.kill.assert_called_once()
