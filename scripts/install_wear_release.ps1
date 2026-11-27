Param(
    [string]$ApkPath,
    [switch]$NoAot
)

$ErrorActionPreference = 'Stop'
$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptRoot
$packageName = "com.gabstra.myworkoutassistant"

if (-not $ApkPath) {
    $ApkPath = Join-Path $repoRoot 'wearos/build/outputs/apk/release/wearos-release.apk'
}
if (-not (Test-Path $ApkPath)) { throw "Missing APK: $ApkPath (run :wearos:assembleRelease first)" }

$deviceLines = (adb devices -l) | Select-Object -Skip 1
$matched = 0
foreach ($line in $deviceLines) {
    if ($line -notmatch '^\s*(\S+)\s+device\b') { continue }
    $serial = $Matches[1]
    if ($line -notmatch 'model:(\S+)') { continue }
    $model = $Matches[1]
    if ($model -notlike 'SM_L*' -and $model -notlike 'SM_R*') { continue }
    Write-Host "== $serial ($model)"
    adb -s $serial install -r $ApkPath
    if ($LASTEXITCODE -ne 0) { throw "Install failed on $serial" }
    if (-not $NoAot) {
        adb -s $serial shell "cmd package compile -m speed -f $packageName"
    }
    $matched++
}
if ($matched -eq 0) { throw "No connected Wear device (SM_L*/SM_R*)" }

# Samsung's firmware ignores every in-app rotation lever (ignoreOrientationRequest and the
# wrist sensor win over manifest orientation and accelerometer_rotation), so the display
# override is part of installing the app, not something the app can do for itself.
& (Join-Path $scriptRoot 'apply_wear_rotation_lock.ps1')
