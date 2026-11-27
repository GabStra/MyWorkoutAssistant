Param(
    [switch]$Revert
)

$ErrorActionPreference = 'Stop'

# Samsung One UI Watch rotates from the wrist sensor even with ignoreOrientationRequest=true and
# ACCELEROMETER_ROTATION=0, so an app cannot lock its own orientation (verified on SM-R860 and
# SM-L310). This display override is the only honored switch (WindowManagerService
# .setFixedToUserRotation, permission SET_ORIENTATION, shell-only) and it persists in
# /data/system/display_settings.xml across reboots. Side effect: rotation is pinned for the whole
# watch, launcher included.

$mode = if ($Revert) { 'default' } else { 'enabled' }

$deviceLines = (adb devices -l) | Select-Object -Skip 1
$matched = 0
foreach ($line in $deviceLines) {
    if ($line -notmatch '^\s*(\S+)\s+device\b') { continue }
    $serial = $Matches[1]
    if ($line -notmatch 'model:(\S+)') { continue }
    $model = $Matches[1]
    if ($model -notlike 'SM_L*' -and $model -notlike 'SM_R*') { continue }
    Write-Host "== $serial ($model)"
    adb -s $serial shell "wm fixed-to-user-rotation $mode -d 0"
    if ($Revert) {
        adb -s $serial shell "wm user-rotation free"
    } else {
        adb -s $serial shell "wm user-rotation lock 0"
    }
    adb -s $serial shell "dumpsys window displays | grep -E 'mCurrentRotation|mFixedToUserRotation'"
    $matched++
}
if ($matched -eq 0) { Write-Warning "No connected Wear device (SM_L*/SM_R*)" }
