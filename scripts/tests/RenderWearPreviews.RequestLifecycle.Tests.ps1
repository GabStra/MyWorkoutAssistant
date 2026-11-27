<#
.SYNOPSIS
Focused request-lifecycle tests for scripts/render_wear_previews.ps1.

.DESCRIPTION
Proves the per-attempt variant-request lifecycle without launching Gradle:

 1. Every attempt gets a unique, atomically written request file inside its own run directory.
 2. The request path reaches exactly one Gradle child through WEAR_PREVIEW_REQUEST_FILE; the
    parent environment is untouched and an invocation that supplies no identity never inherits a
    stale value (so the inventory step and direct invocations cannot pick up a filter).
 3. Two independent attempts run concurrently in separate processes with different ids and
    cannot cross-select; a timed-out attempt is killed without orphaned processes.
 4. A request file left behind by a crashed run is never consumed by a later invocation that
    gets no identity, and cleanup of one attempt never removes another attempt's file.

Controlled "worker" processes are copies of cmd.exe named worker.exe that sleep via PowerShell,
so the test needs no JDK and never touches build output or user data.

Run with: pwsh -NoProfile -File scripts/tests/RenderWearPreviews.RequestLifecycle.Tests.ps1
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

function Stop-TestProcess {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return }
    try { Stop-Process -Id $ProcessId -Force -ErrorAction Stop } catch { }
}

# Load only the functions under test from the renderer without executing its main pipeline.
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
    "Invoke-GradleAttempt",
    "New-PreviewRequestFile",
    "Clear-PreviewRequestFile"
)
$functionTexts = [System.Collections.Generic.List[string]]::new()
foreach ($functionName in $requiredFunctions) {
    $functionAst = $rendererAst.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $functionName
    }, $true)
    if ($null -eq $functionAst) {
        throw "Renderer script no longer defines $functionName"
    }
    $functionTexts.Add($functionAst.Extent.Text)
    . ([scriptblock]::Create($functionAst.Extent.Text))
}
$script:RequestEnvVar = "WEAR_PREVIEW_REQUEST_FILE"
if (-not (Initialize-RendererJobInterop)) {
    throw "Could not initialize the renderer job-object interop. Job-object isolation is required on Windows."
}

$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("wear-preview-request-tests-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null

$functionsFile = Join-Path $tempDir "renderer-functions.ps1"
Set-Content -LiteralPath $functionsFile -Value ($functionTexts -join "`n`n") -Encoding UTF8

$workerScript = Join-Path $tempDir "attempt-worker.ps1"
$workerLines = @(
    'param(',
    '    [string]$FunctionsFile,',
    '    [string]$Gradlew,',
    '    [string]$WorkDir,',
    '    [string]$LogBase,',
    '    [int]$TimeoutSeconds,',
    '    [string]$EnvironmentJson',
    ')',
    '$ErrorActionPreference = "Stop"',
    '. $FunctionsFile',
    '$script:RepoRoot = $WorkDir',
    '$script:Gradlew = $Gradlew',
    '$script:RequestEnvVar = "WEAR_PREVIEW_REQUEST_FILE"',
    '$script:AttemptTokenEnvVar = "WEAR_PREVIEW_ATTEMPT_TOKEN"',
    '$environment = @{}',
    'if ($EnvironmentJson) {',
    '    $parsed = $EnvironmentJson | ConvertFrom-Json -AsHashtable',
    '    foreach ($key in $parsed.Keys) { $environment[$key] = [string]$parsed[$key] }',
    '}',
    'try {',
    '    $result = Invoke-GradleAttempt -GradleArgs @() -TimeoutSeconds $TimeoutSeconds -LogBase $LogBase -Environment $environment',
    '    $result | ConvertTo-Json -Depth 6 -Compress | Set-Content -LiteralPath "$LogBase.result.json" -Encoding UTF8',
    '    exit 0',
    '}',
    'catch {',
    '    $_ | Out-String | Set-Content -LiteralPath "$LogBase.worker-error.txt" -Encoding UTF8',
    '    exit 2',
    '}'
)
Set-Content -LiteralPath $workerScript -Value $workerLines -Encoding UTF8
$workerExe = Join-Path $tempDir "worker.exe"
Copy-Item -LiteralPath (Join-Path $env:SystemRoot "System32\cmd.exe") -Destination $workerExe -Force

$sleepBatch = Join-Path $tempDir "sleep.cmd"
Set-Content -LiteralPath $sleepBatch -Value @(
    "@echo off",
    "powershell -NoProfile -Command `"Start-Sleep -Seconds 300`""
) -Encoding ASCII

$stubGradlew = Join-Path $tempDir "stub-gradlew.bat"
Set-Content -LiteralPath $stubGradlew -Value @(
    "@echo off",
    'echo [%WEAR_PREVIEW_REQUEST_FILE%]>"%MARKER_PATH%"',
    'if defined ATTEMPT_TOKEN_MARKER echo [%WEAR_PREVIEW_ATTEMPT_TOKEN%]>"%ATTEMPT_TOKEN_MARKER%"',
    'if /I not "%STUB_MODE%"=="hang" exit /b 0',
    ('"{0}" /d /c "{1}"' -f $workerExe, $sleepBatch)
) -Encoding ASCII

$script:PwshPath = (Get-Command pwsh).Source

function Start-AttemptWorker {
    param(
        [string]$LogBase,
        [int]$TimeoutSeconds,
        [hashtable]$Environment
    )
    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    $psi.FileName = $script:PwshPath
    $psi.WorkingDirectory = $tempDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $environmentJson = ($Environment | ConvertTo-Json -Compress)
    foreach ($argument in @(
        "-NoProfile", "-File", $workerScript,
        "-FunctionsFile", $functionsFile,
        "-Gradlew", $stubGradlew,
        "-WorkDir", $tempDir,
        "-LogBase", $LogBase,
        "-TimeoutSeconds", [string]$TimeoutSeconds,
        "-EnvironmentJson", $environmentJson
    )) {
        [void]$psi.ArgumentList.Add($argument)
    }
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $psi
    [void]$process.Start()
    return [pscustomobject]@{
        Process = $process
        StdOut  = $process.StandardOutput.ReadToEndAsync()
        StdErr  = $process.StandardError.ReadToEndAsync()
        LogBase = $LogBase
    }
}

function Wait-AttemptWorker {
    param($Worker, [int]$TimeoutSeconds = 120)
    if (-not $Worker.Process.WaitForExit($TimeoutSeconds * 1000)) {
        Stop-TestProcess -ProcessId $Worker.Process.Id
        throw "Attempt worker did not finish within ${TimeoutSeconds}s: $($Worker.LogBase)"
    }
    $null = $Worker.StdOut.Result
    $stdErr = $Worker.StdErr.Result
    $resultPath = "$($Worker.LogBase).result.json"
    if (-not (Test-Path -LiteralPath $resultPath -PathType Leaf)) {
        $workerError = ""
        if (Test-Path -LiteralPath "$($Worker.LogBase).worker-error.txt") {
            $workerError = Get-Content -LiteralPath "$($Worker.LogBase).worker-error.txt" -Raw
        }
        throw "Attempt worker produced no result ($($Worker.LogBase)). stderr=$stdErr workerError=$workerError"
    }
    return (Get-Content -LiteralPath $resultPath -Raw | ConvertFrom-Json)
}

function Close-AttemptWorker {
    param($Worker)
    try { $Worker.Process.Dispose() } catch { }
}

function Get-TempProcesses {
    param([string]$Root, [int]$ExcludeId = 0)
    return @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        if ($_.Id -eq $ExcludeId) { return $false }
        try { return ($_.Path -and $_.Path.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)) } catch { return $false }
    })
}

$allTestPids = [System.Collections.Generic.List[int]]::new()
$allWorkers = [System.Collections.Generic.List[object]]::new()
try {
    # ---------------------------------------------------------------
    # 1. Per-attempt request files are unique, exact, atomic, and
    #    independently clearable (a crashed run cannot affect another).
    # ---------------------------------------------------------------
    $runA = Join-Path $tempDir "run-a"
    $runB = Join-Path $tempDir "run-b"
    New-Item -ItemType Directory -Path $runA, $runB -Force | Out-Null
    $savedRunLogDir = $script:RunLogDir
    try {
        $script:RunLogDir = $runA
        $requestA = New-PreviewRequestFile -Ids @("a-1", "a-2") -AttemptId "batch-0001"
        $script:RunLogDir = $runB
        $requestB = New-PreviewRequestFile -Ids @("b-1") -AttemptId "batch-0001"
    }
    finally {
        $script:RunLogDir = $savedRunLogDir
    }

    Assert-True ($requestA -ne $requestB) "attempts in different runs get different request paths"
    Assert-True ((Split-Path -Parent $requestA) -eq $runA -and (Split-Path -Parent $requestB) -eq $runB) "each request lives in its own run directory"
    Assert-True ((Get-Content -LiteralPath $requestA -Raw) -eq "a-1`na-2") "run A request content is exact"
    Assert-True ((Get-Content -LiteralPath $requestB -Raw) -eq "b-1") "run B request content is exact"
    Assert-True (@(Get-ChildItem -LiteralPath $runA -Filter "*.tmp-*" -File -ErrorAction SilentlyContinue).Count -eq 0) "no temporary request fragment remains"

    # Simulate run B finishing normally and run A dying mid-attempt.
    Clear-PreviewRequestFile -Path $requestB
    Assert-True (-not (Test-Path -LiteralPath $requestB)) "clearing one attempt removes only its own request"
    Assert-True (Test-Path -LiteralPath $requestA) "crashed attempt's request is left untouched by another run's cleanup"
    Clear-PreviewRequestFile -Path $requestA

    # ---------------------------------------------------------------
    # 2. Child environment carries only this attempt's identity, and a
    #    direct invocation never inherits a stale value.
    # ---------------------------------------------------------------
    $runC = Join-Path $tempDir "run-c"
    New-Item -ItemType Directory -Path $runC -Force | Out-Null
    $script:RunLogDir = $runC
    $requestC = New-PreviewRequestFile -Ids @("c-1") -AttemptId "batch-0001"
    $script:RunLogDir = $savedRunLogDir

    $legacyDir = Join-Path $tempDir "output"
    New-Item -ItemType Directory -Path $legacyDir -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $legacyDir "wear-preview-request.txt") -Value "stale-id-from-killed-run" -Encoding UTF8

    $savedEnv = $env:WEAR_PREVIEW_REQUEST_FILE
    $savedTokenEnv = $env:WEAR_PREVIEW_ATTEMPT_TOKEN
    try {
        # The parent shell carries stale values; the attempt supplies none.
        $env:WEAR_PREVIEW_REQUEST_FILE = $requestC
        $env:WEAR_PREVIEW_ATTEMPT_TOKEN = "stale-parent-token"
        $directMarker = Join-Path $tempDir "direct-marker.txt"
        $directTokenMarker = Join-Path $tempDir "direct-token-marker.txt"
        $directWorker = Start-AttemptWorker -LogBase (Join-Path $tempDir "direct-attempt") -TimeoutSeconds 30 `
            -Environment @{ MARKER_PATH = $directMarker; ATTEMPT_TOKEN_MARKER = $directTokenMarker; STUB_MODE = "fast" }
        $allWorkers.Add($directWorker)
        $directResult = Wait-AttemptWorker -Worker $directWorker
        Close-AttemptWorker -Worker $directWorker
        Assert-True ([int]$directResult.ExitCode -eq 0 -and -not [bool]$directResult.TimedOut) "direct attempt succeeds without a supplied request"
        Assert-True ((Get-Content -LiteralPath $directMarker -Raw).Trim() -eq "[]") "direct attempt does not inherit the parent's stale request variable"
        Assert-True ((Get-Content -LiteralPath $directTokenMarker -Raw).Trim() -eq "[]") "direct attempt does not inherit the parent's stale attempt token"
        Assert-True ($env:WEAR_PREVIEW_REQUEST_FILE -eq $requestC) "parent environment is not mutated by the attempt"
        Assert-True ($env:WEAR_PREVIEW_ATTEMPT_TOKEN -eq "stale-parent-token") "parent attempt token is not mutated by the attempt"
    }
    finally {
        if ($null -eq $savedEnv) { Remove-Item Env:WEAR_PREVIEW_REQUEST_FILE -ErrorAction SilentlyContinue }
        else { $env:WEAR_PREVIEW_REQUEST_FILE = $savedEnv }
        if ($null -eq $savedTokenEnv) { Remove-Item Env:WEAR_PREVIEW_ATTEMPT_TOKEN -ErrorAction SilentlyContinue }
        else { $env:WEAR_PREVIEW_ATTEMPT_TOKEN = $savedTokenEnv }
    }
    # ---------------------------------------------------------------
    # 3. Two independent attempts run concurrently with different ids
    #    and one timeout: no cross-selection, no orphaned processes.
    # ---------------------------------------------------------------
    $runD = Join-Path $tempDir "run-d"
    $runE = Join-Path $tempDir "run-e"
    New-Item -ItemType Directory -Path $runD, $runE -Force | Out-Null
    $script:RunLogDir = $runD
    $requestD = New-PreviewRequestFile -Ids @("d-1", "d-2") -AttemptId "batch-0001"
    $script:RunLogDir = $runE
    $requestE = New-PreviewRequestFile -Ids @("e-1") -AttemptId "batch-0001"
    $script:RunLogDir = $savedRunLogDir

    $markerD = Join-Path $tempDir "marker-d.txt"
    $markerE = Join-Path $tempDir "marker-e.txt"
    $tokenMarkerD = Join-Path $tempDir "token-marker-d.txt"
    $tokenMarkerE = Join-Path $tempDir "token-marker-e.txt"

    # Unrelated process that must survive the timeout kill.
    $unrelatedPsi = [System.Diagnostics.ProcessStartInfo]::new()
    $unrelatedPsi.FileName = $workerExe
    $unrelatedPsi.UseShellExecute = $false
    $unrelatedPsi.CreateNoWindow = $true
    [void]$unrelatedPsi.ArgumentList.Add("/d")
    [void]$unrelatedPsi.ArgumentList.Add("/c")
    [void]$unrelatedPsi.ArgumentList.Add($sleepBatch)
    $unrelated = [System.Diagnostics.Process]::Start($unrelatedPsi)
    $allTestPids.Add($unrelated.Id)

    $workerD = Start-AttemptWorker -LogBase (Join-Path $tempDir "attempt-d") -TimeoutSeconds 30 `
        -Environment @{ WEAR_PREVIEW_REQUEST_FILE = $requestD; WEAR_PREVIEW_ATTEMPT_TOKEN = "run-d:batch-0001"; MARKER_PATH = $markerD; ATTEMPT_TOKEN_MARKER = $tokenMarkerD; STUB_MODE = "fast" }
    $allWorkers.Add($workerD)
    $workerDId = $workerD.Process.Id
    $workerE = Start-AttemptWorker -LogBase (Join-Path $tempDir "attempt-e") -TimeoutSeconds 3 `
        -Environment @{ WEAR_PREVIEW_REQUEST_FILE = $requestE; WEAR_PREVIEW_ATTEMPT_TOKEN = "run-e:batch-0001"; MARKER_PATH = $markerE; ATTEMPT_TOKEN_MARKER = $tokenMarkerE; STUB_MODE = "hang" }
    $allWorkers.Add($workerE)
    $workerEId = $workerE.Process.Id

    $resultD = Wait-AttemptWorker -Worker $workerD -TimeoutSeconds 120
    $resultE = Wait-AttemptWorker -Worker $workerE -TimeoutSeconds 120
    Close-AttemptWorker -Worker $workerD
    Close-AttemptWorker -Worker $workerE

    Assert-True ([int]$resultD.ExitCode -eq 0 -and -not [bool]$resultD.TimedOut) "concurrent fast attempt succeeds"
    Assert-True ([bool]$resultE.TimedOut) "concurrent hanging attempt times out"
    Assert-True (@($resultE.RemainingPids).Count -eq 0) "timed-out attempt leaves no owned processes"
    Assert-True ((Get-Content -LiteralPath $markerD -Raw).Trim() -eq "[$requestD]") "concurrent attempt D received its own request path"
    Assert-True ((Get-Content -LiteralPath $markerE -Raw).Trim() -eq "[$requestE]") "concurrent attempt E received its own request path"
    Assert-True ((Get-Content -LiteralPath $tokenMarkerD -Raw).Trim() -eq "[run-d:batch-0001]") "concurrent attempt D received its own attempt token"
    Assert-True ((Get-Content -LiteralPath $tokenMarkerE -Raw).Trim() -eq "[run-e:batch-0001]") "concurrent attempt E received its own attempt token"
    Assert-True ($requestD -ne $requestE) "concurrent attempts used distinct request files"
    Assert-True ($null -eq (Get-Process -Id $workerDId -ErrorAction SilentlyContinue)) "fast attempt worker process exited"
    Assert-True ($null -eq (Get-Process -Id $workerEId -ErrorAction SilentlyContinue)) "hanging attempt worker process exited"

    Start-Sleep -Milliseconds 500
    $tempOrphans = @(Get-TempProcesses -Root $tempDir -ExcludeId $unrelated.Id)
    Assert-True ($tempOrphans.Count -eq 0) "no worker processes from the attempts remain (orphan check)"
    Assert-True ($null -ne (Get-Process -Id $unrelated.Id -ErrorAction SilentlyContinue)) "unrelated process survived the timeout kill"

    Clear-PreviewRequestFile -Path $requestD
    Clear-PreviewRequestFile -Path $requestE
}
finally {
    foreach ($worker in @($allWorkers)) {
        try { if (-not $worker.Process.HasExited) { Stop-TestProcess -ProcessId $worker.Process.Id } } catch { }
        Close-AttemptWorker -Worker $worker
    }
    foreach ($processId in @($allTestPids)) {
        Stop-TestProcess -ProcessId $processId
    }
    if (Test-Path -LiteralPath $tempDir) {
        Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($script:Failures.Count -eq 0) {
    Write-Host "All $script:Checks request-lifecycle checks passed." -ForegroundColor Green
    exit 0
}

Write-Host "$($script:Failures.Count) of $script:Checks request-lifecycle checks FAILED:" -ForegroundColor Red
foreach ($failure in $script:Failures) { Write-Host "  - $failure" -ForegroundColor Red }
exit 1
