<#
.SYNOPSIS
Focused regression tests for the Gradle "daemon disappeared after BUILD SUCCESSFUL" handling
in scripts/render_wear_previews.ps1.

.DESCRIPTION
Gradle's client can exit non-zero with "the daemon has disappeared" after printing BUILD
SUCCESSFUL; the exact cause was not reproduced. Invoke-GradleAttempt must preserve the real
client exit code and only flag the anomaly. Build completion is decided by the caller from this
attempt's written artifacts; the anomaly alone must never become success. Real failures and
timeouts must stay failures. No real Java processes are started; a stub gradlew.bat emits the
controlled stdout/stderr and exit code.

Run with: pwsh -NoProfile -File scripts/tests/RenderWearPreviews.DaemonAnomaly.Tests.ps1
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
    if ($Condition) { Write-Host "PASS: $Message" -ForegroundColor Green }
    else { $script:Failures.Add($Message); Write-Host "FAIL: $Message" -ForegroundColor Red }
}

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $RendererScript) { $RendererScript = Join-Path $repoRoot "scripts/render_wear_previews.ps1" }
$RendererScript = (Resolve-Path -LiteralPath $RendererScript).Path

$tokens = $null
$parseErrors = $null
$rendererAst = [System.Management.Automation.Language.Parser]::ParseFile($RendererScript, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count -gt 0) { throw "Renderer script has parse errors: $($parseErrors[0].Message)" }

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
    "Test-FileRewrittenSince",
    "Select-AttemptManifestRecords",
    "Test-BatchArtifactComplete",
    "Invoke-GradleAttempt"
)
foreach ($functionName in $requiredFunctions) {
    $functionAst = $rendererAst.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $functionName
    }, $true)
    if ($null -eq $functionAst) { throw "Renderer script no longer defines $functionName" }
    . ([scriptblock]::Create($functionAst.Extent.Text))
}
if (-not (Initialize-RendererJobInterop)) { throw "Could not initialize the renderer job-object interop." }

$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("render-daemon-anomaly-tests-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null

function New-StubGradlew {
    param([string]$Name, [string[]]$Lines)
    $path = Join-Path $tempDir "$Name.bat"
    Set-Content -LiteralPath $path -Value (@("@echo off") + $Lines) -Encoding ASCII
    return $path
}

$savedRepoRoot = $script:RepoRoot
$savedGradlew = $script:Gradlew
$savedRequestEnvVar = $script:RequestEnvVar
$script:RepoRoot = $tempDir
$script:RequestEnvVar = "WEAR_PREVIEW_REQUEST_FILE"
try {
    # 1. Build succeeded (BUILD SUCCESSFUL) but the daemon vanished before the result.
    $script:Gradlew = New-StubGradlew -Name "gradlew-daemon-gone" -Lines @(
        "echo Creating the single-use daemon...",
        "echo BUILD SUCCESSFUL in 1s",
        "echo The message received from the daemon indicates that the daemon has disappeared. 1>&2",
        "echo FAILURE: Build failed with an exception. 1>&2",
        "exit /b 1"
    )
    $r = Invoke-GradleAttempt -GradleArgs @() -TimeoutSeconds 30 -LogBase (Join-Path $tempDir "attempt-success")
    Assert-True ([int]$r.ExitCode -eq 1) "daemon-gone-after-success keeps the real client exit code 1"
    Assert-True ([bool]$r.DaemonAnomaly) "daemon-gone-after-success sets DaemonAnomaly"
    Assert-True ([int]$r.OriginalExitCode -eq 1) "daemon-gone-after-success preserves OriginalExitCode 1"
    Assert-True (-not [bool]$r.TimedOut) "daemon-gone-after-success is not a timeout"
    $outText = Get-Content -LiteralPath (Join-Path $tempDir "attempt-success.out.log") -Raw
    Assert-True ($outText -match "\[renderer\] Gradle printed BUILD SUCCESSFUL") "out log records the daemon anomaly"

    # 2. Real build failure must remain a failure.
    $script:Gradlew = New-StubGradlew -Name "gradlew-failed" -Lines @(
        "echo BUILD FAILED in 1s",
        "echo FAILURE: Build failed with an exception. 1>&2",
        "exit /b 1"
    )
    $r = Invoke-GradleAttempt -GradleArgs @() -TimeoutSeconds 30 -LogBase (Join-Path $tempDir "attempt-failed")
    Assert-True ([int]$r.ExitCode -eq 1) "real build failure stays exit 1"
    Assert-True (-not [bool]$r.DaemonAnomaly) "real build failure does not set DaemonAnomaly"

    # 3. Daemon disappearance without a completed build must remain a failure.
    $script:Gradlew = New-StubGradlew -Name "gradlew-daemon-gone-early" -Lines @(
        "echo Starting the build...",
        "echo The message received from the daemon indicates that the daemon has disappeared. 1>&2",
        "exit /b 1"
    )
    $r = Invoke-GradleAttempt -GradleArgs @() -TimeoutSeconds 30 -LogBase (Join-Path $tempDir "attempt-early")
    Assert-True ([int]$r.ExitCode -eq 1) "daemon-gone-without-build-success stays exit 1"
    Assert-True (-not [bool]$r.DaemonAnomaly) "daemon-gone-without-build-success does not set DaemonAnomaly"

    # 4. Batch artifact evidence must cover every requested id with this attempt's token.
    $attemptToken = "run-x:batch-0001"
    $records = @(
        [pscustomobject]@{ id = "a"; status = "rendered"; attemptToken = $attemptToken },
        [pscustomobject]@{ id = "b"; status = "failed"; attemptToken = $attemptToken }
    )
    Assert-True (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $records -AttemptToken $attemptToken) "all requested ids recorded with this attempt's token counts as complete evidence"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b", "c") -Records $records -AttemptToken $attemptToken)) "a missing requested id is not complete evidence"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a") -Records @() -AttemptToken $attemptToken)) "no records is not complete evidence"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $records -AttemptToken "run-y:batch-0001")) "another attempt's same-id records are not complete evidence"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $records -AttemptToken "")) "a blank attempt token fails closed"

    # 5. Inventory freshness: a stale artifact must not be trusted.
    $freshPath = Join-Path $tempDir "fresh-artifact.json"
    Set-Content -LiteralPath $freshPath -Value "[]" -Encoding UTF8
    $before = (Get-Item -LiteralPath $freshPath).LastWriteTimeUtc.AddSeconds(-5)
    Assert-True (Test-FileRewrittenSince -Path $freshPath -BeforeUtc $before) "artifact rewritten after the stamp is fresh"
    $after = (Get-Item -LiteralPath $freshPath).LastWriteTimeUtc.AddSeconds(5)
    Assert-True (-not (Test-FileRewrittenSince -Path $freshPath -BeforeUtc $after)) "artifact older than the stamp is stale"
    Assert-True (-not (Test-FileRewrittenSince -Path (Join-Path $tempDir "absent.json") -BeforeUtc $before)) "a missing artifact is not fresh"
}
finally {
    $script:RepoRoot = $savedRepoRoot
    $script:Gradlew = $savedGradlew
    $script:RequestEnvVar = $savedRequestEnvVar
    if (Test-Path -LiteralPath $tempDir) { Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue }
}

Write-Host ""
if ($script:Failures.Count -eq 0) {
    Write-Host "All $script:Checks daemon-anomaly checks passed." -ForegroundColor Green
    exit 0
}
Write-Host "$($script:Failures.Count) of $script:Checks daemon-anomaly checks FAILED:" -ForegroundColor Red
foreach ($failure in $script:Failures) { Write-Host "  - $failure" -ForegroundColor Red }
exit 1
