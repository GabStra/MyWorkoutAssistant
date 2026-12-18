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
