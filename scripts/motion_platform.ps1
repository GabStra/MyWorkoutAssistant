# Platform-aware defaults shared by the exercise-motion launchers.
# Windows keeps the historical locations; Linux resolves project-local tools.

function Test-MotionWindowsHost {
    return [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT
}

function Get-MotionRepoRoot {
    return Split-Path -Parent $PSScriptRoot
}

function Get-DefaultLlamaServerCommand {
    if (Test-MotionWindowsHost) {
        return "C:\llama.cpp\current\llama-server.exe"
    }
    $configuredDirectory = $env:EXERCISE_MOTION_LLAMA_CPP_DIR
    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($configuredDirectory)) {
        $candidates += Join-Path $configuredDirectory "llama-server"
    }
    $toolsDirectory = Join-Path (Join-Path (Get-MotionRepoRoot) "tools") "llama.cpp"
    $candidates += Join-Path (Join-Path $toolsDirectory "b13435") "llama-server"
    $candidates += Join-Path $toolsDirectory "llama-server"
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    return "llama-server"
}

function Get-LocalMotionPythonCandidates {
    $repoRoot = Get-MotionRepoRoot
    if (Test-MotionWindowsHost) {
        return @(
            (Join-Path $repoRoot ".scratch/exercise-motion-cuda-venv/Scripts/python.exe"),
            "C:\Users\gabri\miniconda3\envs\mwa-motion-cuda\python.exe"
        )
    }
    return @(Join-Path $repoRoot ".venv-linux/bin/python")
}
