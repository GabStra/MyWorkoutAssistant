from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "render_wear_previews.ps1"


def _require_pwsh() -> str:
    pwsh = shutil.which("pwsh")
    if not pwsh:
        pytest.skip("pwsh is not installed on this host")
    return pwsh


def test_render_wear_previews_parses_cleanly_in_pwsh() -> None:
    pwsh = _require_pwsh()
    cmd = (
        f"$t = $null; $e = $null; "
        f"[void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{SCRIPT_PATH}', [ref]$t, [ref]$e); "
        f"if ($e.Count -gt 0) {{ $e | ForEach-Object {{ $_.Message }}; exit 1 }}"
    )
    result = subprocess.run(
        [pwsh, "-NoProfile", "-Command", cmd],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"AST parse failed:\n{result.stdout}\n{result.stderr}"


def test_render_wear_previews_has_linux_guards() -> None:
    text = SCRIPT_PATH.read_text(encoding="utf-8")
    assert 'if (Test-WindowsHost) { "gradlew.bat" } else { "gradlew" }' in text
    assert 'Get-NativeExecutableName -Name "jstack"' in text
    assert "if (-not (Test-WindowsHost)) { return $false }" in text
    assert "Get-ProcessDescendantIds -RootProcessId" in text


def test_linux_job_interop_and_process_tree_termination() -> None:
    pwsh = _require_pwsh()
    # Extract the helper functions up to Invoke-GradleAttempt by dot-sourcing
    # platform_common.ps1 and running the relevant functions in a sub-script.
    ps_code = f"""
$ErrorActionPreference = 'Stop'
. '{REPO_ROOT / "scripts" / "platform_common.ps1"}'
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{SCRIPT_PATH}', [ref]$tokens, [ref]$errors)
if ($errors.Count -gt 0) {{ throw "Parse errors" }}

$wanted = @(
    'Initialize-RendererJobInterop',
    'New-RendererJob',
    'Close-RendererJob',
    'Add-ProcessToRendererJob',
    'Get-VerifiedDescendantProcessIds',
    'Stop-RendererProcesses',
    'Get-RendererAttemptProcessIds'
)
foreach ($fn in $ast.FindAll({{ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $wanted -contains $n.Name }}, $true)) {{
    Invoke-Expression $fn.Extent.Text
}}

if (Initialize-RendererJobInterop) {{ throw "Expected Initialize-RendererJobInterop to return false on Linux" }}
if ((New-RendererJob) -ne [IntPtr]::Zero) {{ throw "Expected New-RendererJob to return IntPtr::Zero on Linux" }}

$proc = Start-Process -FilePath 'sleep' -ArgumentList @('30') -PassThru
Start-Sleep -Milliseconds 100
$killInfo = Stop-RendererProcesses -Launcher $proc -JobHandle ([IntPtr]::Zero) -PreJavaPids @()
if ($killInfo.Remaining.Count -ne 0) {{ throw "Expected 0 remaining processes, got $($killInfo.Remaining -join ',')" }}
if (-not $proc.HasExited) {{ throw "Expected launched sleep process to have exited" }}
Write-Output 'OK'
"""
    result = subprocess.run(
        [pwsh, "-NoProfile", "-Command", ps_code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"pwsh helper test failed:\n{result.stdout}\n{result.stderr}"
    assert "OK" in result.stdout
