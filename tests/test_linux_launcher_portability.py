"""Linux routing of the PowerShell launchers (SDK tools, llama-server, python)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
PWSH = shutil.which("pwsh")

pytestmark = pytest.mark.skipif(PWSH is None, reason="pwsh is required for the launcher scripts")


def _run_pwsh(command: str, *, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        [PWSH, "-NoProfile", "-Command", command],
        capture_output=True, text=True, timeout=60, check=True, env=env,
    )
    return completed.stdout.strip()


def test_android_sdk_tools_resolve_without_windows_suffix_or_separator(tmp_path):
    for folder, tool in (("platform-tools", "adb"), ("emulator", "emulator")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / tool).write_text("")
    (tmp_path / "local.properties").write_text(f"sdk.dir={tmp_path}\n")
    output = _run_pwsh(
        f". '{SCRIPTS / 'android_environment.ps1'}'; "
        f"Resolve-AndroidAdbPath -RepoRoot '{tmp_path}'; "
        f"Resolve-AndroidEmulatorPath -RepoRoot '{tmp_path}'"
    ).splitlines()
    assert output == [str(tmp_path / "platform-tools" / "adb"), str(tmp_path / "emulator" / "emulator")]


def test_llama_server_default_prefers_project_local_build_and_honors_override(tmp_path):
    default = _run_pwsh(f". '{SCRIPTS / 'motion_platform.ps1'}'; Get-DefaultLlamaServerCommand")
    assert default.endswith("llama-server") and "\\" not in default and ".exe" not in default
    (tmp_path / "llama-server").write_text("")
    overridden = _run_pwsh(
        f". '{SCRIPTS / 'motion_platform.ps1'}'; Get-DefaultLlamaServerCommand",
        env={"EXERCISE_MOTION_LLAMA_CPP_DIR": str(tmp_path), "PATH": str(Path(PWSH).parent)},
    )
    assert overridden == str(tmp_path / "llama-server")


def test_linux_python_candidate_is_the_project_venv():
    candidates = _run_pwsh(f". '{SCRIPTS / 'motion_platform.ps1'}'; Get-LocalMotionPythonCandidates").splitlines()
    assert candidates == [str(REPO_ROOT / ".venv-linux" / "bin" / "python")]


@pytest.mark.parametrize("name", [
    "run_cross_device_alarm_e2e.ps1", "run_cross_device_open_phone_app_e2e.ps1",
    "run_cross_device_resume_discard_e2e.ps1", "run_multi_profile_paired_sync_e2e.ps1",
    "run_multi_profile_ungated_sync_observation_e2e.ps1", "run_exercise_motion_library.ps1",
    "run_exercise_motion_bake_and_rank.ps1", "run_exercise_motion_generation.ps1",
    "run_exercise_segment_detection.ps1", "start_clef_flash_server.ps1",
])
def test_launchers_have_no_hardcoded_windows_drive_paths(name):
    source = (SCRIPTS / name).read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"""['"][A-Za-z]:\\""", code)


def test_hidden_window_parameters_are_empty_on_linux():
    output = _run_pwsh(f". '{SCRIPTS / 'platform_common.ps1'}'; (Get-HiddenWindowParameters).Count")
    assert output == "0"


def test_gradle_wrapper_resolves_to_the_posix_script():
    output = _run_pwsh(f". '{SCRIPTS / 'android_environment.ps1'}'; Get-GradleWrapperPath -RepoRoot '{REPO_ROOT}'")
    assert output == str(REPO_ROOT / "gradlew")


def test_process_tree_terminator_stops_a_child_and_its_descendant():
    command = (
        f". '{SCRIPTS / 'platform_common.ps1'}'; "
        "$p = Start-Process bash -ArgumentList '-c','\"sleep 60 & wait\"' -PassThru; "
        "Start-Sleep -Milliseconds 300; "
        "$kids = Get-ProcessDescendantIds -RootProcessId $p.Id; "
        "$ok = Stop-ProcessTreeById -ProcessId $p.Id; "
        "Start-Sleep -Milliseconds 200; "
        "$alive = @($kids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue }).Count; "
        "\"$ok $($kids.Count) $alive\""
    )
    assert _run_pwsh(command) == "True 1 0"


def test_launchers_use_portable_helpers_instead_of_windows_literals():
    offenders = []
    for path in sorted(SCRIPTS.glob("*.ps1")):
        if path.name in {"platform_common.ps1", "android_environment.ps1", "render_wear_previews.ps1"}:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            if line.lstrip().startswith("#"):
                continue
            guarded = any("$IsWindows" in earlier for earlier in lines[max(0, number - 9):number])
            if re.search(r"-WindowStyle\s+Hidden|gradlew\.bat|\.\\gradlew", line) and not guarded:
                offenders.append(f"{path.name}:{number}")
    assert offenders == []


E2E_BOOT_SCRIPTS = [
    "run_cross_device_open_phone_app_e2e.ps1",
    "run_cross_device_alarm_e2e.ps1",
    "run_cross_device_resume_discard_e2e.ps1",
    "run_cross_device_sync_e2e.ps1",
    "run_wear_e2e.ps1",
]


@pytest.mark.parametrize("name", E2E_BOOT_SCRIPTS)
def test_e2e_boot_helpers_parse_cleanly_and_parenthesize_device_kind_check(name):
    path = SCRIPTS / name
    source = path.read_text(encoding="utf-8")
    assert not re.search(r"\bif\s*\(\s*Get-DeviceKind\b[^()]*-ne\b", source)
    errors = _run_pwsh(
        "$tokens = $null; $errs = $null; "
        f"[System.Management.Automation.Language.Parser]::ParseFile('{path}', [ref]$tokens, [ref]$errs) | Out-Null; "
        "$errs.Count"
    )
    assert errors == "0"


@pytest.mark.parametrize("name", E2E_BOOT_SCRIPTS)
def test_e2e_start_emulator_wait_loop_matches_watch_and_survives_empty_getprop(name, tmp_path):
    script_path = SCRIPTS / name
    fake_emulator = tmp_path / "emulator"
    fake_emulator.write_text("#!/usr/bin/env bash\n")
    fake_adb = tmp_path / "adb"
    fake_adb.write_text("#!/usr/bin/env bash\n")
    start_fn = "Start-WearEmulator" if name == "run_wear_e2e.ps1" else "Start-Emulator"
    invoke_expr = (
        "Start-WearEmulator"
        if name == "run_wear_e2e.ps1"
        else "Start-Emulator -deviceKind 'watch' -forcedAvdName 'MWA_Wear_API35'"
    )
    # Extract only helper function ASTs so script body side effects never execute.
    command = f"""
$ErrorActionPreference = 'Stop'
$tokens = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{script_path}', [ref]$tokens, [ref]$errs)
if ($errs.Count -gt 0) {{ throw "Parse errors: $($errs.Count)" }}
$wanted = @(
    'Get-DeviceCharacteristics', 'Is-Emulator', 'Is-WearEmulator', 'Get-DeviceKind',
    'Wait-ForEmulatorBoot', '{start_fn}'
)
foreach ($fn in $ast.FindAll({{ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $wanted }}, $false)) {{
    Invoke-Expression $fn.Extent.Text
}}
$adb = '{fake_adb}'
$WearAvdName = 'MWA_Wear_API35'
$script:poll = 0
$script:bootPoll = 0
function Resolve-EmulatorPath {{ return '{fake_emulator}' }}
function Get-ExecutablePath([object]$p) {{ return [string]$p }}
function Start-Process {{ param($FilePath, $ArgumentList) }}
function Start-Sleep {{ param($Seconds) }}
function Get-ConnectedDevices {{
    $script:poll++
    if ($script:poll -eq 1) {{ return @() }}
    return @(
        [PSCustomObject]@{{ Serial = 'emulator-5554'; State = 'device' }},
        [PSCustomObject]@{{ Serial = 'emulator-5556'; State = 'device' }}
    )
}}
function Handle-Adb([string[]]$arguments) {{
    if ($arguments -contains 'ro.build.characteristics') {{
        if ($arguments -contains 'emulator-5554') {{ return 'emulator' }}
        if ($arguments -contains 'emulator-5556') {{ return 'emulator,nosdcard,watch' }}
    }}
    if ($arguments -contains 'sys.boot_completed') {{
        $script:bootPoll++
        if ($script:bootPoll -eq 1) {{ return $null }}
        return '1'
    }}
    return ''
}}
function Invoke-ExternalCommand {{ param([string]$commandPath, [string[]]$arguments = @()) Handle-Adb $arguments }}
function adb {{ Handle-Adb $args }}
{invoke_expr}
"""
    assert _run_pwsh(command).splitlines()[-1] == "emulator-5556"
