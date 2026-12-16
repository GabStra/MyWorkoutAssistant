param(
 [switch]$ReviewCorrection,
 [Parameter(Mandatory)][string]$PhoneEmulatorSerial,
 [Parameter(Mandatory)][string]$WearEmulatorSerial,
 [Parameter(Mandatory)][string]$ExpectedPhoneAvdName,
 [Parameter(Mandatory)][string]$ExpectedWearAvdName,
 [Parameter(Mandatory)][string]$ApkDirectory
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $PSScriptRoot 'android_environment.ps1')
$adb = Resolve-AndroidAdbPath -RepoRoot $repoRoot
$pkg = 'com.gabstra.myworkoutassistant.syncsafe'
$runId = [guid]::NewGuid().ToString('N')
$evidence = Join-Path $repoRoot "build/wod_session/real-completion-isolated/$runId"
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
 $path=Join-Path $ApkDirectory $name
 & $adb -s $serial install -r $path | Out-Host
 if ($LASTEXITCODE -ne 0) { throw "Failed to install isolated package on $serial" }
}
function Wear-Test($class,$method) {
 & pwsh -NoProfile -File (Join-Path $PSScriptRoot 'run_wear_e2e.ps1') -IsolatedPackage -SkipAssemble -SkipInstall -NoLogcat -WearEmulatorSerial $WearEmulatorSerial -TestClass $class -TestMethod $method 2>&1 |
  Tee-Object -FilePath (Join-Path $evidence "$method-wear.log")
 if ($LASTEXITCODE -ne 0) { throw "Wear test $class#$method failed" }
}
function Phone-Test($class,$method,[string[]]$extras = @()) {
 $instrumentArguments=@('-s',$PhoneEmulatorSerial,'shell','am','instrument','-w','-r','-e','class',"com.gabstra.myworkoutassistant.e2e.$class#$method",'-e','run_id',$runId) + $extras + @("$pkg.test/androidx.test.runner.AndroidJUnitRunner")
 $output=@(& $adb @instrumentArguments 2>&1); $code=$LASTEXITCODE
 $output | Set-Content -LiteralPath (Join-Path $evidence "$method.log") -Encoding utf8
 if ($code -ne 0 -or ($output -join "`n") -notmatch '(?m)^OK \(1 test\)' -or ($output -join "`n") -match 'FAILURES!!!|INSTRUMENTATION_FAILED') { throw "Phone test $class#$method failed; see $evidence" }
}
function Read-WearFixture([string]$name) {
 if ($name -notin @('real-completion-fixture.json','real-completion-history.txt')) { throw 'Unexpected fixture name' }
 $path = "files/$name"
 $value = @(& $adb -s $WearEmulatorSerial shell run-as $pkg cat $path 2>$null)
 if ($LASTEXITCODE -eq 0) { return $value -join "`n" }
 # A minified release is not debuggable, so run-as is unavailable. The verified Wear
 # emulator is userdebug; use its root shell only for these exact isolated fixture files.
 $uid = ((& $adb -s $WearEmulatorSerial shell id -u) -join '').Trim()
 if ($LASTEXITCODE -ne 0 -or $uid -ne '0') { throw 'Release fixture requires a rooted Wear emulator' }
 $value = @(& $adb -s $WearEmulatorSerial shell cat "/data/data/$pkg/$path")
 if ($LASTEXITCODE -ne 0) { throw 'Could not read isolated Wear fixture' }
 return $value -join "`n"
}
Assert-Device $PhoneEmulatorSerial $ExpectedPhoneAvdName
Assert-Device $WearEmulatorSerial $ExpectedWearAvdName
Install-Test $PhoneEmulatorSerial 'mobile-debug.apk'
Install-Test $PhoneEmulatorSerial 'mobile-debug-androidTest.apk'
Install-Test $WearEmulatorSerial 'wearos-debug.apk'
Install-Test $WearEmulatorSerial 'wearos-debug-androidTest.apk'
if ($ReviewCorrection) {
 Wear-Test 'ReviewFixtureSeedE2ETest' 'seedReviewFixtureForPairedPhone'
} else {
 Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'seedIsolatedWorkout'
}
$json = Read-WearFixture 'real-completion-fixture.json'
if (!$json) { throw 'Isolated workout fixture could not be read' }
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($json)).TrimEnd('=').Replace('+','-').Replace('/','_')
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'seedIsolatedWorkout' @('-e','fixture_b64',$b64)
if ($ReviewCorrection) {
 Wear-Test 'WearCompletionVsLastE2ETest' 'completionReview_correctsOneSetWithoutReplayingCompletion'
 $history = (Read-WearFixture 'real-completion-history.txt').Trim()
 if ($history -notmatch '^[0-9a-fA-F-]{36}$') { throw 'Missing corrected history ID' }
 Phone-Test 'PhoneRealCompletionSyncE2ETest' 'verifyCorrectedCompletion' @('-e','history_id',$history)
 Write-Output "Verified corrected history on paired phone. Evidence: $evidence"
 return
}
Wear-Test 'WearRealCompletionSyncE2ETest' 'completeWorkoutAndVerifyJournal'
$history = (Read-WearFixture 'real-completion-history.txt').Trim()
if ($history -notmatch '^[0-9a-fA-F-]{36}$') { throw 'Missing real completed history ID' }
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'rejectStaleWorkoutBeforeHistoryArrives'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'sendCompletedHistory'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'verifyCompletedHistoryArrived' @('-e','history_id',$history)
Phone-Test 'MultiProfilePairedSyncE2ETest' 'captureManualSyncWorkBaseline'
Phone-Test 'MultiProfilePairedSyncE2ETest' 'triggerIsolatedManualSyncAndWait'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'verifyCompletionJournalRetired'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'recordBaselineBeforeHistoricalRecovery'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'createUnqueuedHistoricalWorkout'
foreach ($serial in @($PhoneEmulatorSerial, $WearEmulatorSerial)) {
 & $adb -s $serial shell log -t HistoryRecovery "inventory-e2e-$runId"
 if ($LASTEXITCODE -ne 0) { throw 'Could not mark compact-inventory log baseline' }
}
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'requestHistoricalInventory'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'verifyUnqueuedHistoricalRecovery'
foreach ($entry in @(@($PhoneEmulatorSerial, 'Sent compact history inventory'), @($WearEmulatorSerial, 'Received compact history inventory'))) {
 $lines = @(& $adb -s $entry[0] logcat -d -v brief 'HistoryRecovery:D' '*:S')
 $marker = -1
 for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "inventory-e2e-$runId") { $marker = $i } }
 if ($marker -lt 0 -or -not (@($lines | Select-Object -Skip ($marker + 1)) -match [regex]::Escape($entry[1]))) {
  throw "Compact history inventory was not observed on $($entry[0])"
 }
}
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'removeHistoricalDetailsForRecoveryTest'
Phone-Test 'MultiProfilePairedSyncE2ETest' 'captureManualSyncWorkBaseline'
Phone-Test 'MultiProfilePairedSyncE2ETest' 'triggerIsolatedManualSyncAndWait'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'verifyUnqueuedHistoricalRecovery'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'rememberHistoricalConflictBaseline'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'seedHistoricalConflict'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'requestHistoricalInventoryDirect'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'verifyHistoricalConflictFlagged'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'verifyHistoricalConflictUnchanged'
Phone-Test 'PhoneRealCompletionSyncE2ETest' 'deleteHistoricalWorkoutWithTombstone'
Phone-Test 'MultiProfilePairedSyncE2ETest' 'captureManualSyncWorkBaseline'
Phone-Test 'MultiProfilePairedSyncE2ETest' 'triggerIsolatedManualSyncAndWait'
Wear-Test 'WearRealCompletionSyncSeedE2ETest' 'verifyHistoricalDeletion'
"history_id=$history" | Set-Content -LiteralPath (Join-Path $evidence 'completed-history.txt')
Write-Host "REAL_COMPLETION_SYNC_PASS run_id=$runId evidence=$evidence visual_phases=not_tested"
