"""Exercise the Linux wrapper's workspace exclusion with two real processes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process supervisor")
def test_rejected_second_invocation_cannot_replace_active_plan(tmp_path):
    pwsh = os.environ.get("MOTION_TEST_PWSH") or shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is not installed")
    root = Path(__file__).resolve().parents[1]
    marker = tmp_path / "started"
    preflight = tmp_path / "preflight"
    fake = tmp_path / "python with spaces"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "if sys.argv[1:3] == ['-m', 'exercise_motion_pkg.runtime_preflight']:\n"
        f"    open({str(preflight)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        "    sys.exit(0)\n"
        "if sys.argv[1].endswith('motion_posix_supervisor.py'):\n"
        "    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n"
        f"open({str(marker)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        "time.sleep(60)\n"
    )
    fake.chmod(0o755)
    common = [pwsh, "-NoLogo", "-NoProfile", "-File",
              str(root / "scripts/run_exercise_motion_youtube_bake_and_rank.ps1"),
              "-WorkspaceRoot", str(tmp_path / "workspace with spaces"),
              "-PythonCommand", str(fake),
              "-SourceOutcomeIndexJson", str(tmp_path / "outcomes.json"),
              "-YouTubePreviewCacheDir", str(tmp_path / "previews"),
              "-ExerciseMotionContractCacheDir", str(tmp_path / "contracts")]
    first = subprocess.Popen(common + ["-ExerciseName", "test squat", "-ExerciseId", "first"],
                             cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while not marker.exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        assert marker.exists(), "first invocation did not reach discovery"
        preflight_args = json.loads(preflight.read_text())
        assert preflight_args[preflight_args.index("--docker-image") + 1] == "myworkoutassistant/gvhmr:torch2.3-cu121"
        args = json.loads(marker.read_text())
        assert args[args.index("--llama-cpp-mtmd-batch-max-tokens") + 1] == "1024"
        assert Path(args[args.index("--llama-cpp-model") + 1]) == root / "models/Qwen3.5-9B-Q6_K/Qwen3.5-9B-Q6_K.gguf"
        second = subprocess.run(common + ["-ExerciseName", "Test Squat", "-ExerciseId", "second"],
                                cwd=root, capture_output=True, text=True, timeout=20)
        assert second.returncode != 0
        assert "already using this workspace" in second.stderr
        directory = tmp_path / "workspace with spaces/test-squat-e2e"
        assert json.loads((directory / "test-squat-plan.json").read_text(encoding="utf-8-sig"))["exercises"][0]["id"] == "first"
        lock = directory / ".exercise-motion-run.lock.json"
        original_inode = lock.stat().st_ino
        first.send_signal(signal.SIGTERM)
        first.wait(timeout=10)
        assert lock.stat().st_ino == original_inode
    finally:
        if first.poll() is None:
            first.kill()
            first.wait(timeout=10)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process supervisor")
def test_discovery_handoff_to_bake_preserves_linux_paths(tmp_path):
    pwsh = os.environ.get("MOTION_TEST_PWSH") or shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is not installed")
    root = Path(__file__).resolve().parents[1]
    bake_args = tmp_path / "bake-args.json"
    fake = tmp_path / "python with spaces"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "a = sys.argv[1:]\n"
        "if a[:2] == ['-m', 'exercise_motion_pkg.runtime_preflight']: sys.exit(0)\n"
        "if a[0].endswith('motion_posix_supervisor.py'): os.execv(sys.executable, [sys.executable, *a])\n"
        "if 'find-youtube-videos' in a:\n"
        "    Path(a[a.index('--out-json') + 1]).write_text(json.dumps({'exercises': [{'candidates': [{'status': 'recommended'}]}]}))\n"
        "    sys.exit(0)\n"
        f"Path({str(bake_args)!r}).write_text(json.dumps(a))\n"
        "sys.exit(23)\n"
    )
    fake.chmod(0o755)
    args = [pwsh, "-NoLogo", "-NoProfile", "-File",
            str(root / "scripts/run_exercise_motion_youtube_bake_and_rank.ps1"),
            "-ExerciseName", "test squat", "-WorkspaceRoot", str(tmp_path / "workspace with spaces"),
            "-PythonCommand", str(fake), "-SourceOutcomeIndexJson", str(tmp_path / "outcomes.json"),
            "-YouTubePreviewCacheDir", str(tmp_path / "previews"),
            "-ExerciseMotionContractCacheDir", str(tmp_path / "contracts")]
    result = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0  # fake bake deliberately fails after recording arguments
    assert bake_args.exists(), result.stderr
    actual = json.loads(bake_args.read_text())
    assert "bake-and-rank" in actual
    assert "--use-reconstruction-docker" in actual
    assert actual[actual.index("--reconstruction-docker-image") + 1] == "myworkoutassistant/gvhmr:torch2.3-cu121"
    assert Path(actual[actual.index("--body-model-root") + 1]) == root / "third_party/GVHMR/inputs/checkpoints/body_models"
    assert "workspace with spaces" in actual[actual.index("--workspace") + 1]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process supervisor")
def test_approved_context_is_passed_unchanged_into_the_real_plan(tmp_path):
    pwsh = os.environ.get("MOTION_TEST_PWSH") or shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is not installed")
    root = Path(__file__).resolve().parents[1]
    source = json.loads((root / "work/retained/ohp/source_selection.json").read_text())
    context = source["exerciseMotionContract"]["motionContext"]
    context_file = tmp_path / "approved context.json"
    context_file.write_text(json.dumps(context), encoding="utf-8")
    marker = tmp_path / "started"
    fake = tmp_path / "python with spaces"
    fake.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "if sys.argv[1:3] == ['-m', 'exercise_motion_pkg.runtime_preflight']: sys.exit(0)\n"
        "if sys.argv[1].endswith('motion_posix_supervisor.py'): os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n"
        f"open({str(marker)!r}, 'w').write('ready')\n"
        "time.sleep(60)\n"
    )
    fake.chmod(0o755)
    workspace = tmp_path / "workspace"
    args = [pwsh, "-NoLogo", "-NoProfile", "-File", str(root / "scripts/run_exercise_motion_youtube_bake_and_rank.ps1"),
            "-ExerciseName", "Barbell Overhead Press", "-ExerciseId", "retained-id",
            "-MotionContextJson", str(context_file), "-WorkspaceRoot", str(workspace),
            "-PythonCommand", str(fake), "-SourceOutcomeIndexJson", str(tmp_path / "outcomes.json"),
            "-YouTubePreviewCacheDir", str(tmp_path / "previews"),
            "-ExerciseMotionContractCacheDir", str(tmp_path / "contracts")]
    process = subprocess.Popen(args, cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 20
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        assert marker.exists(), process.stderr.read() if process.poll() is not None else "discovery not reached"
        plan = json.loads((workspace / "barbell-overhead-press-e2e/barbell-overhead-press-plan.json").read_text(encoding="utf-8-sig"))
        exercise = plan["exercises"][0]
        assert exercise["id"] == "retained-id"
        assert exercise["name"] == "Barbell Overhead Press"
        assert exercise["motionContext"] == context
        from exercise_motion_pkg.youtube import extract_workout_plan_exercises
        from exercise_motion_pkg.definition_ingestion import _has_trusted_explicit_definition
        entries = extract_workout_plan_exercises(plan)
        assert len(entries) == 1
        assert _has_trusted_explicit_definition(entries[0].motion_context)
        pending = json.loads(json.dumps(entries[0].motion_context))
        pending["exerciseDefinition"]["review"]["status"] = "pending"
        assert not _has_trusted_explicit_definition(pending)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
