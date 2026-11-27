<#
.SYNOPSIS
Focused process-isolation tests for scripts/render_wear_previews.ps1.

.DESCRIPTION
Regression coverage for the renderer timeout cleanup. The runner must terminate
only processes owned by the exact render attempt (via its Windows job object or
a verified descendant tree) and must never kill an unrelated java/javaw process
that starts concurrently, nor one that existed before the attempt.

The controlled "java" processes are copies of cmd.exe named java.exe that sleep
via timeout, so the test does not depend on a JDK and does not touch build
output or user data.

Run with: pwsh -NoProfile -File scripts/tests/RenderWearPreviews.ProcessIsolation.Tests.ps1
Exit code 0 means every check passed.
#>
[CmdletBinding()]
param(
    [string]$RendererScript = ""
)

$ErrorActionPreference = "Stop"
$script:Failures = [System.Collections.Generic.List[string]]::new()
$script:Checks = 0

function Assert-True {
    param([bool]$Condition, [string]$Message)
    $script:Checks++
    if ($Condition) {
        Write-Host "PASS: $Message" -ForegroundColor Green
    }
    else {
        $script:Failures.Add($Message)
        Write-Host "FAIL: $Message" -ForegroundColor Red
    }
}

function Assert-ProcessAlive {
    param([int]$ProcessId, [string]$Message)
    Assert-True ($null -ne (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) $Message
}

function Assert-ProcessDead {
    param([int]$ProcessId, [string]$Message)
    Assert-True ($null -eq (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) $Message
}

function Stop-TestProcess {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return }
    try { Stop-Process -Id $ProcessId -Force -ErrorAction Stop } catch { }
}

# Load only the process-ownership functions from the renderer without executing
# its main pipeline (which would launch Gradle and render previews).
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $RendererScript) {
    $RendererScript = Join-Path $repoRoot "scripts/render_wear_previews.ps1"
}
$RendererScript = (Resolve-Path -LiteralPath $RendererScript).Path

$tokens = $null
$parseErrors = $null
$rendererAst = [System.Management.Automation.Language.Parser]::ParseFile($RendererScript, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count -gt 0) {
    throw "Renderer script has parse errors: $($parseErrors[0].Message)"
}

$requiredFunctions = @(
    "Initialize-RendererJobInterop",
    "New-RendererJob",
    "Close-RendererJob",
    "Add-ProcessToRendererJob",
    "Get-VerifiedDescendantProcessIds",
    "Get-RendererAttemptProcessIds",
    "Write-BoundedThreadDumps",
    "Stop-RendererProcesses",
    "Read-TaskText",
    "Invoke-GradleAttempt"
)
foreach ($functionName in $requiredFunctions) {
    $functionAst = $rendererAst.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $functionName
    }, $true)
    if ($null -eq $functionAst) {
        throw "Renderer script no longer defines $functionName"
    }
    . ([scriptblock]::Create($functionAst.Extent.Text))
}

if (-not (Initialize-RendererJobInterop)) {
    throw "Could not initialize the renderer job-object interop. Job-object isolation is required on Windows."
}

$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("render-cleanup-tests-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null

# A copy of cmd.exe named java.exe sleeps without depending on a JDK. Renaming
# it proves the tests exercise java/javaw-named processes specifically.
$javaExe = Join-Path $tempDir "java.exe"
Copy-Item -LiteralPath (Join-Path $env:SystemRoot "System32\cmd.exe") -Destination $javaExe -Force

# The sleep batch keeps the renamed cmd.exe process alive without needing a
# console (timeout.exe fails under redirected stdio).
$sleepBatch = Join-Path $tempDir "sleep.cmd"
Set-Content -LiteralPath $sleepBatch -Value @(
    "@echo off",
    "powershell -NoProfile -Command `"Start-Sleep -Seconds 300`""
) -Encoding ASCII

function New-SleepingJava {
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $javaExe
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    [void]$psi.ArgumentList.Add("/d")
    [void]$psi.ArgumentList.Add("/c")
    [void]$psi.ArgumentList.Add($sleepBatch)
    return [System.Diagnostics.Process]::Start($psi)
}

function New-LauncherBatch {
    param([string]$Path)
    $lines = @(
        "@echo off",
        "`"$javaExe`" /d /c `"$sleepBatch`""
    )
    Set-Content -LiteralPath $Path -Value $lines -Encoding ASCII
}

function Start-Launcher {
    param([string]$BatchPath)
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $env:ComSpec
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    [void]$psi.ArgumentList.Add("/d")
    [void]$psi.ArgumentList.Add("/c")
    [void]$psi.ArgumentList.Add($BatchPath)
    return [System.Diagnostics.Process]::Start($psi)
}

function Wait-JavaDescendant {
    param([int]$LauncherId, [int]$TimeoutSeconds = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        foreach ($candidate in @([RendererProcessJob]::GetDescendantProcessIds($LauncherId))) {
            $proc = Get-Process -Id $candidate -ErrorAction SilentlyContinue
            if ($null -ne $proc -and $proc.ProcessName -eq "java") { return $candidate }
        }
        Start-Sleep -Milliseconds 100
    }
    throw "Launcher $LauncherId did not spawn a java-named descendant within ${TimeoutSeconds}s"
}

function Wait-ProcessName {
    param([int]$ProcessId, [int]$TimeoutSeconds = 15)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
        if ($null -ne $proc -and $proc.ProcessName -eq "java") { return }
        Start-Sleep -Milliseconds 100
    }
    throw "Process $ProcessId did not start as a java-named process within ${TimeoutSeconds}s"
}

$launcherBatch = Join-Path $tempDir "launch.cmd"
New-LauncherBatch -Path $launcherBatch
$allTestPids = [System.Collections.Generic.HashSet[int]]::new()
$jobHandles = [System.Collections.Generic.List[IntPtr]]::new()

try {
    # ------------------------------------------------------------------
    # 1. Job-object path: owned tree dies, concurrent unrelated java lives.
    # ------------------------------------------------------------------
    $preExisting = New-SleepingJava
    [void]$allTestPids.Add($preExisting.Id)
    Wait-ProcessName -ProcessId $preExisting.Id

    $job = New-RendererJob
    [void]$jobHandles.Add($job)
    Assert-True ($job -ne [IntPtr]::Zero) "job object created for attempt"

    $launcher = Start-Launcher -BatchPath $launcherBatch
    [void]$allTestPids.Add($launcher.Id)
    $assigned = Add-ProcessToRendererJob -Process $launcher -JobHandle $job
    Assert-True $assigned "launcher assigned to owned job object"
    $ownedPid = Wait-JavaDescendant -LauncherId $launcher.Id
    [void]$allTestPids.Add($ownedPid)

    # Starts after the attempt began and is NOT in the pre-attempt snapshot;
    # this is the exact case the old "kill every new java" logic broke.
    $concurrent = New-SleepingJava
    [void]$allTestPids.Add($concurrent.Id)
    Wait-ProcessName -ProcessId $concurrent.Id
    Start-Sleep -Milliseconds 200

    $jobPids = @([RendererProcessJob]::QueryProcessIds($job))
    Assert-True ($jobPids -contains $ownedPid) "owned java process is inside the job"
    Assert-True ($jobPids -notcontains $concurrent.Id) "concurrent unrelated java is not in the job"
    Assert-True ($jobPids -notcontains $preExisting.Id) "pre-existing java is not in the job"

    $killInfo = Stop-RendererProcesses -Launcher $launcher -JobHandle $job -PreJavaPids @($preExisting.Id)

    Assert-ProcessDead $ownedPid "timeout kill removed the owned java process"
    Assert-ProcessDead $launcher.Id "timeout kill removed the owned launcher"
    Assert-ProcessAlive $preExisting.Id "pre-existing unrelated java survived the timeout kill"
    Assert-ProcessAlive $concurrent.Id "concurrently started unrelated java survived the timeout kill"
    Assert-True (@($killInfo.Killed) -contains $ownedPid) "kill report includes the owned pid"
    Assert-True (@($killInfo.Killed) -notcontains $concurrent.Id) "kill report excludes the unrelated pid"
    Assert-True (@($killInfo.Remaining).Count -eq 0) "no owned processes remain after timeout kill"

    Close-RendererJob -JobHandle $job
    [void]$jobHandles.Remove($job)
    $job = [IntPtr]::Zero

    # ------------------------------------------------------------------
    # 2. Verified-tree fallback: no job handle still kills only descendants.
    # ------------------------------------------------------------------
    $fallbackUnrelated = New-SleepingJava
    [void]$allTestPids.Add($fallbackUnrelated.Id)
    Wait-ProcessName -ProcessId $fallbackUnrelated.Id

    $fallbackLauncher = Start-Launcher -BatchPath $launcherBatch
    [void]$allTestPids.Add($fallbackLauncher.Id)
    $fallbackOwnedPid = Wait-JavaDescendant -LauncherId $fallbackLauncher.Id
    [void]$allTestPids.Add($fallbackOwnedPid)

    $fallbackConcurrent = New-SleepingJava
    [void]$allTestPids.Add($fallbackConcurrent.Id)
    Wait-ProcessName -ProcessId $fallbackConcurrent.Id
    Start-Sleep -Milliseconds 200

    $fallbackInfo = Stop-RendererProcesses -Launcher $fallbackLauncher -JobHandle ([IntPtr]::Zero) -PreJavaPids @($fallbackUnrelated.Id)

    Assert-ProcessDead $fallbackOwnedPid "fallback kill removed the verified descendant"
    Assert-ProcessDead $fallbackLauncher.Id "fallback kill removed the owned launcher"
    Assert-ProcessAlive $fallbackUnrelated.Id "fallback kill left the unrelated java process alive"
    Assert-ProcessAlive $fallbackConcurrent.Id "fallback kill left the concurrently started java process alive"
    Assert-True (@($fallbackInfo.Killed) -notcontains $fallbackConcurrent.Id) "fallback kill report excludes the unrelated pid"

    # ------------------------------------------------------------------
    # 3. End-to-end attempt timeout path (stub Gradle launcher).
    # ------------------------------------------------------------------
    $attemptMarker = Join-Path $tempDir "attempt-started.txt"
    $fakeGradlew = Join-Path $tempDir "fake-gradlew.bat"
    $fakeLines = @(
        "@echo off",
        "echo started>$attemptMarker",
        "`"$javaExe`" /d /c `"$sleepBatch`""
    )
    Set-Content -LiteralPath $fakeGradlew -Value $fakeLines -Encoding ASCII

    $attemptUnrelated = New-SleepingJava
    [void]$allTestPids.Add($attemptUnrelated.Id)
    Wait-ProcessName -ProcessId $attemptUnrelated.Id
    $javaBeforeAttempt = @(Get-Process -Name java, javaw -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)

    $savedRepoRoot = $script:RepoRoot
    $savedGradlew = $script:Gradlew
    try {
        $script:RepoRoot = $tempDir
        $script:Gradlew = $fakeGradlew
        $attemptResult = Invoke-GradleAttempt -GradleArgs @() -TimeoutSeconds 2 -LogBase (Join-Path $tempDir "attempt")
    }
    finally {
        $script:RepoRoot = $savedRepoRoot
        $script:Gradlew = $savedGradlew
    }

    Assert-True ([bool]$attemptResult.TimedOut) "attempt reports timeout"
    Assert-True ([bool]$attemptResult.JobAssigned) "attempt launcher joined the owned job"
    Assert-True (Test-Path -LiteralPath $attemptMarker) "stub Gradle launcher actually ran"
    Assert-True (@($attemptResult.KilledPids).Count -gt 0) "attempt kill report lists owned pids"
    Assert-True (@($attemptResult.RemainingPids).Count -eq 0) "attempt left no owned processes"
    Assert-ProcessAlive $attemptUnrelated.Id "attempt timeout left the concurrent unrelated java alive"
    $javaAfterAttempt = @(Get-Process -Name java, javaw -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
    $unexpectedSurvivors = @($javaAfterAttempt | Where-Object { $javaBeforeAttempt -notcontains $_ })
    Assert-True ($unexpectedSurvivors.Count -eq 0) "attempt timeout left no unowned java processes"

    # ------------------------------------------------------------------
    # 4. Guard process still alive (the test host itself is not collateral).
    # ------------------------------------------------------------------
    Assert-ProcessAlive $PID "test host process survived all cleanup paths"
}
finally {
    foreach ($processId in @($allTestPids)) {
        Stop-TestProcess -ProcessId $processId
    }
    foreach ($handle in @($jobHandles)) {
        Close-RendererJob -JobHandle $handle
    }
    if (Test-Path -LiteralPath $tempDir) {
        Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($script:Failures.Count -eq 0) {
    Write-Host "All $script:Checks process-isolation checks passed." -ForegroundColor Green
    exit 0
}

Write-Host "$($script:Failures.Count) of $script:Checks process-isolation checks FAILED:" -ForegroundColor Red
foreach ($failure in $script:Failures) { Write-Host "  - $failure" -ForegroundColor Red }
exit 1

