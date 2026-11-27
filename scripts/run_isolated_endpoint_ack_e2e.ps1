param(
 [Parameter(Mandatory)][string]$PhoneEmulatorSerial,
 [Parameter(Mandatory)][string]$WearEmulatorSerial,
 [Parameter(Mandatory)][string]$ExpectedPhoneAvdName,
 [Parameter(Mandatory)][string]$ExpectedWearAvdName,
 [Parameter(Mandatory)][string]$ApkDirectory,
 [switch]$UiOnly
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $PSScriptRoot 'android_environment.ps1')
$adb = Resolve-AndroidAdbPath -RepoRoot $repoRoot
$pkg = 'com.gabstra.myworkoutassistant.syncsafe'
$runId = [guid]::NewGuid().ToString('N')
$evidence = Join-Path $repoRoot "build/wod_session/endpoint-ack-isolated/$runId"
New-Item -ItemType Directory -Path $evidence -Force | Out-Null

function Assert-Device($serial,$expected) {
 if ($serial -notmatch '^emulator-\d+$') { throw 'Only emulators are permitted' }
 $name = (& $adb -s $serial shell getprop ro.boot.qemu.avd_name).Trim()
 $boot = (& $adb -s $serial shell getprop sys.boot_completed).Trim()
 if ($LASTEXITCODE -ne 0 -or $name -ne $expected -or $boot -ne '1') { throw "Wrong or unbooted emulator $serial" }
 $status = (& $adb -s $serial shell am broadcast -a com.google.android.gms.wearable.EMULATOR --es operation get-pairing-status) -join ' '
 if ($status -notmatch 'Peer:\[[^\]]+,true,true\]') { throw "Pairing not connected on $serial" }
}
function Install-Test($serial,$name) {
 $path = Join-Path $ApkDirectory $name
 & $adb -s $serial install -r $path | Out-Host
 if ($LASTEXITCODE -ne 0) { throw "Failed to install isolated package on $serial" }
}
function Wear-Test($class,$method) {
 & pwsh -NoProfile -File (Join-Path $PSScriptRoot 'run_wear_e2e.ps1') -IsolatedPackage -SkipAssemble -SkipInstall -NoLogcat -WearEmulatorSerial $WearEmulatorSerial -TestClass $class -TestMethod $method 2>&1 |
  Tee-Object -FilePath (Join-Path $evidence "$method-wear.log")
 if ($LASTEXITCODE -ne 0) { throw "Wear test $class#$method failed" }
}
function Phone-Test($class,$method,[string[]]$extras = @()) {
 $instrumentArguments = @('-s',$PhoneEmulatorSerial,'shell','am','instrument','-w','-r','-e','class',"com.gabstra.myworkoutassistant.e2e.$class#$method",'-e','run_id',$runId) + $extras + @("$pkg.test/androidx.test.runner.AndroidJUnitRunner")
 $output = @(& $adb @instrumentArguments 2>&1); $code = $LASTEXITCODE
 $output | Set-Content -LiteralPath (Join-Path $evidence "$method.log") -Encoding utf8
 if ($code -ne 0 -or ($output -join "`n") -notmatch '(?m)^OK \(1 test\)' -or ($output -join "`n") -match 'FAILURES!!!|INSTRUMENTATION_FAILED') { throw "Phone test $class#$method failed; see $evidence" }
}

Assert-Device $PhoneEmulatorSerial $ExpectedPhoneAvdName
Assert-Device $WearEmulatorSerial $ExpectedWearAvdName
if ($UiOnly) {
 Install-Test $PhoneEmulatorSerial 'mobile-debug-androidTest.apk'
 Phone-Test 'PhoneSyncProgressSessionTest' 'twoProfileTransactionsKeepOneContinuousProgress'
 Phone-Test 'PhoneSyncProgressSessionTest' 'watchAcknowledgedProgressIsPublishedOnceAndStaysVisible'
 Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'shortAnimatedStatusIsHorizontallyCentered'
 Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'animatedLoadingTextWrapsLongProfileInsideBounds'
 Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'completedOverlayWrapsLongProfileInsideSafePadding'
 Wear-Test 'WearSyncStatusLayoutE2ETest' 'longProfileWrapsInsideRoundScreenForProcessingAndCompletion'
 Write-Host "SYNC_UI_ISOLATED_PASS run_id=$runId evidence=$evidence"
 return
}
Install-Test $PhoneEmulatorSerial 'mobile-debug.apk'
Install-Test $PhoneEmulatorSerial 'mobile-debug-androidTest.apk'
Install-Test $WearEmulatorSerial 'wearos-debug.apk'
Install-Test $WearEmulatorSerial 'wearos-debug-androidTest.apk'

# Reset only the test-only ACK gate; app data is preserved.
Wear-Test 'WearSyncAckHoldE2ETest' 'clearAckHoldState'

# Seed the same isolated workout fixture on both sides so the delayed manual sync has real
# payload data to apply and complete.
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'seedIsolatedWorkout'
$json = @(& $adb -s $WearEmulatorSerial shell run-as $pkg cat files/real-completion-fixture.json 2>$null) -join "`n"
if ($LASTEXITCODE -ne 0) {
 $uid = ((& $adb -s $WearEmulatorSerial shell id -u) -join '').Trim()
 if ($LASTEXITCODE -ne 0 -or $uid -ne '0') { throw 'Release fixture requires a rooted Wear emulator' }
 $json = @(& $adb -s $WearEmulatorSerial shell cat "/data/data/$pkg/files/real-completion-fixture.json") -join "`n"
 if ($LASTEXITCODE -ne 0) { throw 'Could not read isolated Wear fixture' }
}
if (!$json) { throw 'Isolated workout fixture could not be read' }
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)).TrimEnd('=').Replace('+','-').Replace('/','_')
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'seedIsolatedWorkout' @('-e','fixture_b64',$b64)

# 1) Cancel while the real Wear ACK is genuinely held.
Phone-Test 'PhoneToWearEndpointAckE2ETest' 'cancelDuringHeldEndpointAck'
# 2) Two real probes compete with one cancellation; neither may start work.
Phone-Test 'PhoneToWearEndpointAckE2ETest' 'competingRequestAndCancelDuringHeldEndpointAck'
# 3) ACK delayed past the legacy 5s budget; the real manual sync must complete.
Phone-Test 'PhoneToWearEndpointAckE2ETest' 'delayedProbeAckCompletesRealSync'

# Receiver-side timing and real-backup-apply verification.
Wear-Test 'WearSyncAckHoldE2ETest' 'verifyDelayedProbeAckAndRealSyncCompletion'
Wear-Test 'WearSyncAckHoldE2ETest' 'clearAckHoldState'
Phone-Test 'PhoneSyncProgressSessionTest' 'twoProfileTransactionsKeepOneContinuousProgress'
Phone-Test 'PhoneSyncProgressSessionTest' 'watchAcknowledgedProgressIsPublishedOnceAndStaysVisible'
Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'shortAnimatedStatusIsHorizontallyCentered'
Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'animatedLoadingTextWrapsLongProfileInsideBounds'
Phone-Test 'LoadingOverlayLongLabelLayoutTest' 'completedOverlayWrapsLongProfileInsideSafePadding'
Wear-Test 'WearSyncStatusLayoutE2ETest' 'longProfileWrapsInsideRoundScreenForProcessingAndCompletion'

"run_id=$runId" | Set-Content -LiteralPath (Join-Path $evidence 'run.txt')
Write-Host "ENDPOINT_ACK_ISOLATED_PASS run_id=$runId evidence=$evidence"
