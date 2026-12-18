"""Exercise warm-worker launch construction without contacting Docker or a GPU."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


@pytest.mark.parametrize("mode", ["toolkit", "devices", "invalid", "devices-failure"])
def test_warm_worker_nvidia_args_and_failures(tmp_path: Path, mode: str):
    pwsh = os.environ.get("MOTION_TEST_PWSH") or shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell is not installed")
    root = Path(__file__).resolve().parents[1]
    command = textwrap.dedent(r"""
        $ErrorActionPreference = 'Stop'
        $tokens = $null; $errors = $null
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($env:WRAPPER, [ref]$tokens, [ref]$errors)
        if ($errors.Count) { throw ($errors | Out-String) }
        $f = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Start-GvhmrWarmWorkerSingle' }, $true)
        Invoke-Expression $f.Extent.Text
        $script:captured = @(); $script:leaseCount = 0; $script:helperSelection = ''
        $script:GvhmrWorkerStartedOnce = $false
        $PythonCommand = 'fakepython'; $ReconstructionDockerImage = 'test-image'
        $ReconstructionDockerGpus = 'device=GPU-selected'; $GvhmrWorkerStartupTimeoutSeconds = 5
        $env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE = ''
        if ($env:CASE -eq 'toolkit') { Remove-Item Env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE -ErrorAction SilentlyContinue }
        elseif ($env:CASE -eq 'devices-failure') { $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE = 'devices' }
        else { $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE = $env:CASE }
        function fakepython {
            $script:helperSelection = $args[-1]
            if ($env:CASE -eq 'devices-failure') { $global:LASTEXITCODE = 1; return 'synthetic failure' }
            $global:LASTEXITCODE = 0
            return '["--device","/dev/nvidia1","--volume","/host/libcuda.so:/usr/local/nvidia/lib64/libcuda.so.1:ro","--env","CUDA_VISIBLE_DEVICES=GPU-selected"]'
        }
        function Acquire-MotionServiceSessionLease { param($SessionDirectory, $Stage) $script:leaseCount++; return $SessionDirectory }
        function Set-MotionServiceSessionRuntimeOwner { }
        function Test-MotionRunCancelRequested { return $false }
        function Invoke-BoundedMotionDocker {
            param([string[]]$Arguments, [int]$TimeoutSeconds)
            $global:LASTEXITCODE = 0
            if ($Arguments[0] -eq 'image') { return 'sha256:example' }
            if ($Arguments[0] -eq 'run') {
                $script:captured = $Arguments
                '{"loadSeconds":1,"gpuName":"fake"}' | Set-Content -LiteralPath (Join-Path $env:SESSION 'ready.json')
                return 'fake-container'
            }
            throw 'unexpected Docker call'
        }
        try {
            $worker = Start-GvhmrWarmWorkerSingle -SessionDir $env:SESSION -MountRoot $env:SESSION -WorkerScriptPath (Join-Path $env:REPO 'exercise_motion_pkg/gvhmr_warm_worker.py')
            if ($env:CASE -in @('invalid','devices-failure')) { throw 'Expected failure was not raised' }
            if ($script:leaseCount -ne 1 -or $worker.containerId -ne 'fake-container') { throw 'Lease or startup failed' }
            if ('--user' -notin $script:captured -or 'HOME=/tmp' -notin $script:captured) { throw 'Host UID and writable home are required' }
            if ($env:CASE -eq 'toolkit') {
                if ('--gpus' -notin $script:captured -or '/dev/nvidia1' -in $script:captured) { throw 'Toolkit options changed' }
            } else {
                if ('--gpus' -in $script:captured -or '/dev/nvidia1' -notin $script:captured) { throw 'Direct device options missing' }
                if ($script:helperSelection -ne 'device=GPU-selected') { throw 'Wrong GPU selection' }
            }
        } catch {
            Write-Host ('CAUGHT: ' + $_.Exception.Message)
            if ($env:CASE -notin @('invalid','devices-failure')) { throw }
            if ($script:leaseCount -ne 0 -or $script:captured.Count -ne 0) { throw 'Invalid GPU options acquired lease or launched container' }
            if ($env:CASE -eq 'invalid' -and $_.Exception.Message -notlike '*Unsupported EXERCISE_MOTION_DOCKER_NVIDIA_MODE*') { throw }
            if ($env:CASE -eq 'devices-failure' -and $_.Exception.Message -notlike '*Cannot prepare direct NVIDIA device mounts*') { throw }
        }
    """)
    env = os.environ | {"WRAPPER": str(root / "scripts/run_exercise_motion_workout_plan.ps1"),
                        "REPO": str(root), "SESSION": str(tmp_path / "session"), "CASE": mode}
    result = subprocess.run([pwsh, "-NoProfile", "-Command", command], cwd=root,
                            env=env, text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_workout_plan_linux_defaults_and_explicit_overrides(tmp_path: Path):
    pwsh = os.environ.get("MOTION_TEST_PWSH") or shutil.which("pwsh")
    if not pwsh or os.name == "nt":
        pytest.skip("Linux PowerShell required")
    root = Path(__file__).resolve().parents[1]
    wrapper = root / "scripts/run_exercise_motion_workout_plan.ps1"
    lines = wrapper.read_text(encoding="utf-8-sig").splitlines()
    params = [next(line.strip() for line in lines if line.strip().startswith(f"[string]${name} ="))
              for name in ("LlamaCppBaseUrl", "LlamaCppServerCommand")]
    project = tmp_path / "project with spaces"
    scripts = project / "scripts"
    scripts.mkdir(parents=True)
    local_python = project / ".venv-linux/bin/python"
    local_python.parent.mkdir(parents=True)
    local_python.touch()
    probe = scripts / "probe.ps1"
    source = wrapper.read_text(encoding="utf-8-sig")
    start = source.index("function Resolve-MotionPythonCommand {")
    end = source.index("\nfunction Invoke-PythonModule", start)
    resolver = source[start:end]
    probe.write_text("param(\n" + "\n".join(params).rstrip(",") + "\n)\n" + resolver + r"""
@{ url = $LlamaCppBaseUrl; server = $LlamaCppServerCommand; python = (Resolve-MotionPythonCommand '') } | ConvertTo-Json -Compress
""")
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ | {"WRAPPER": str(wrapper), "HOME": str(home)}
    env.pop("EXERCISE_MOTION_LLAMA_CPP_DIR", None)
    env.pop("EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND", None)
    env.pop("EXERCISE_MOTION_PYTHON", None)
    def run(arguments, environment):
        import json
        result = subprocess.run([pwsh, "-NoProfile", "-File", str(probe), *arguments],
                                env=environment, capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    actual = run([], env)
    assert actual == {"url": "http://127.0.0.1:18761", "server": str(project / "tools/llama.cpp/llama-server"), "python": str(local_python)}
    local_build = project / "tools/llama.cpp/b13435"
    local_build.mkdir(parents=True)
    (local_build / "llama-server").touch()
    assert run([], env)["server"] == str(local_build / "llama-server")
    custom = tmp_path / "custom-llama"
    custom.mkdir()
    (custom / "llama-server").touch()
    assert run([], env | {"EXERCISE_MOTION_LLAMA_CPP_DIR": str(custom)})["server"] == str(custom / "llama-server")
    explicit = run(["-LlamaCppBaseUrl", "http://127.0.0.1:19999", "-LlamaCppServerCommand", "/custom/server"], env)
    assert explicit["url"] == "http://127.0.0.1:19999"
    assert explicit["server"] == "/custom/server"
    overridden = run([], env | {"EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND": "/env/server", "EXERCISE_MOTION_PYTHON": "/env/python"})
    assert overridden["server"] == "/env/server"
    assert overridden["python"] == "/env/python"
