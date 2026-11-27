<#
.SYNOPSIS
Focused tests for attempt-bound manifest evidence in scripts/render_wear_previews.ps1.

.DESCRIPTION
The render manifest is a single append-only JSONL shared by every attempt. Two runner processes
may render the same variant ids concurrently and their records can interleave. These checks prove
that only records carrying this attempt's unique `attemptToken` count as evidence for this
attempt, so an unrelated attempt (including a crashed/stale one) can never certify another:

 1. Same-id records from a concurrent attempt are ignored, even when they appear inside this
    attempt's read range.
 2. Completeness needs every requested id from this attempt's own token.
 3. Crash/stale records (old run token or untagged) never satisfy completeness.
 4. A blank attempt token fails closed instead of accepting ambiguity.
 5. Malformed/interleaved manifest lines are skipped without breaking the read.

No Gradle, Robolectric or emulator is launched; a temporary manifest file is the only input.

Run with: pwsh -NoProfile -File scripts/tests/RenderWearPreviews.AttemptBoundManifest.Tests.ps1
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

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $RendererScript) {
    $RendererScript = Join-Path $repoRoot "scripts/render_wear_previews.ps1"
}
$RendererScript = (Resolve-Path -LiteralPath $RendererScript).Path

$tokens = $null
$parseErrors = $null
$rendererAst = [System.Management.Automation.Language.Parser]::ParseFile($RendererScript, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count -gt 0) { throw "Renderer script has parse errors: $($parseErrors[0].Message)" }

$requiredFunctions = @(
    "Get-ManifestRecordsSince",
    "Select-AttemptManifestRecords",
    "Test-BatchArtifactComplete"
)
foreach ($functionName in $requiredFunctions) {
    $functionAst = $rendererAst.Find({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $functionName
    }, $true)
    if ($null -eq $functionAst) { throw "Renderer script no longer defines $functionName" }
    . ([scriptblock]::Create($functionAst.Extent.Text))
}

$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("wear-preview-attempt-manifest-tests-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null
$savedManifestPath = $script:ManifestPath
$script:ManifestPath = Join-Path $tempDir "render-manifest.jsonl"

try {
    $currentToken = "run-current:batch-0001"
    $otherToken = "run-other:batch-0001"
    $staleToken = "run-crashed:batch-0001"
    # Interleaved writes from several attempts for the same ids, plus an untagged crash record
    # and a malformed line (a partially flushed concurrent append).
    $lines = @(
        ('{"id":"a","status":"rendered","attemptToken":"' + $currentToken + '"}'),
        ('{"id":"a","status":"rendered","attemptToken":"' + $otherToken + '"}'),
        ('{"id":"b","status":"rendered","attemptToken":"' + $otherToken + '"}'),
        ('{"id":"b","status":"rendered","attemptToken":"' + $staleToken + '"}'),
        '{"id":"b","status":"rendered"}',
        '{"id":"b", broken json',
        ('{"id":"b","status":"failed","attemptToken":"' + $currentToken + '"}')
    )
    Set-Content -LiteralPath $script:ManifestPath -Value ($lines -join "`n") -Encoding UTF8

    # 1. Real read: malformed line is skipped, all valid records are returned.
    $allRecords = @(Get-ManifestRecordsSince -Offset 0 -Path $script:ManifestPath)
    Assert-True ($allRecords.Count -eq 6) "manifest read skips the malformed line (6 valid records; got $($allRecords.Count))"

    # 2. Same-id overlapping attempts: current attempt's records are exactly a + b.
    $mine = @(Select-AttemptManifestRecords -RequestedIds @("a", "b") -Records $allRecords -AttemptToken $currentToken)
    $mineIds = @($mine | ForEach-Object { [string]$_.id } | Sort-Object)
    Assert-True ($mine.Count -eq 2 -and ($mineIds -join ",") -eq "a,b") "selection keeps only this attempt's same-id records (got $($mine.Count): $($mineIds -join ','))"
    Assert-True (@($mine | Where-Object { [string]$_.attemptToken -ne $currentToken }).Count -eq 0) "selection drops records from other/stale/untagged attempts"
    Assert-True (-not (@($mine | ForEach-Object { [string]$_.id }) -contains "c")) "selection ignores ids outside the request"
    Assert-True (@(Select-AttemptManifestRecords -RequestedIds @("a", "b") -Records $allRecords -AttemptToken "").Count -eq 0) "blank token selects nothing"

    # 3. Completeness: both ids present in this attempt => complete.
    Assert-True (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $allRecords -AttemptToken $currentToken) "both ids from this attempt is complete evidence"

    # 4. Concurrent run's full artifact set must not certify this attempt for an id it did not
    #    render. Re-read from an offset that starts at the other attempt's same-id records.
    $afterConcurrentWrites = @(Get-ManifestRecordsSince -Offset 1 -Path $script:ManifestPath)
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $afterConcurrentWrites -AttemptToken $currentToken)) "other attempt's same-id records in range do not certify this attempt"
    Assert-True (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $afterConcurrentWrites -AttemptToken $otherToken) "the other token only certifies its own complete set"

    # 5. Crash/stale-only records never certify a later attempt.
    $staleOnly = @($allRecords | Where-Object { [string]$_.attemptToken -eq $staleToken -or -not ($_.PSObject.Properties.Name -contains "attemptToken") })
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $staleOnly -AttemptToken $currentToken)) "stale/untagged crash records do not certify a new attempt"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $allRecords -AttemptToken $staleToken)) "a stale token cannot certify ids it never wrote"

    # 6. Ambiguity fails closed: no token or no records is never complete.
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $allRecords -AttemptToken "")) "blank attempt token fails closed"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records @() -AttemptToken $currentToken)) "no records is not complete evidence"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @() -Records $allRecords -AttemptToken $currentToken)) "empty request is not complete evidence"

    # 7. A fresh attempt that has written nothing yet sees an empty selection even though stale
    #    and concurrent records exist for its requested ids.
    $freshToken = "run-fresh:batch-0001"
    Assert-True (@(Select-AttemptManifestRecords -RequestedIds @("a", "b") -Records $allRecords -AttemptToken $freshToken).Count -eq 0) "an attempt with no records selects nothing"
    Assert-True (-not (Test-BatchArtifactComplete -RequestedIds @("a", "b") -Records $allRecords -AttemptToken $freshToken)) "an attempt with no records cannot claim completeness"
}
finally {
    $script:ManifestPath = $savedManifestPath
    if (Test-Path -LiteralPath $tempDir) {
        Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($script:Failures.Count -eq 0) {
    Write-Host "All $script:Checks attempt-bound manifest checks passed." -ForegroundColor Green
    exit 0
}
Write-Host "$($script:Failures.Count) of $script:Checks attempt-bound manifest checks FAILED:" -ForegroundColor Red
foreach ($failure in $script:Failures) { Write-Host "  - $failure" -ForegroundColor Red }
exit 1
