# Invoked by run_cross_device_sync_e2e.ps1 -RecurringLiveMode. No app relaunch or instrumentation retry.
param(
    [switch]$AuthoritativeRestore,
    [Parameter(Mandatory)][ValidatePattern('^emulator-\d+$')][string]$Phone,
    [Parameter(Mandatory)][ValidatePattern('^emulator-\d+$')][string]$Watch
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "platform_common.ps1")
$hiddenWindow = Get-HiddenWindowParameters
. (Join-Path $PSScriptRoot "android_environment.ps1")
$root = Split-Path -Parent $PSScriptRoot
$package = 'com.gabstra.myworkoutassistant.rxcheck'
$run = 'live_' + [guid]::NewGuid().ToString('N')
$logs = Join-Path $root "build/recurring-live/$run"
New-Item -ItemType Directory -Path $logs -Force | Out-Null
Write-Host "Live sync receipts: $logs"
$devices = @($Phone, $Watch)
$peers = @{}
$processes = @{}
$appPids = @{}
$installed = @()
$recorders = @{}
function Wait-Stage([string]$serial, [string]$stage) {
    $deadline = [DateTime]::UtcNow.AddSeconds(180)
    do {
        foreach ($target in $devices) {
            if ($processes[$target].HasExited) { throw "$target exited before $stage. Inspect $logs" }
            if ($appPids[$target] -and (adb -s $target shell pidof $package) -ne $appPids[$target]) {
                throw "$target changed process while waiting for $stage"
            }
        }
        $value = adb -s $serial shell run-as $package cat "cache/$run-$stage" 2>$null
        if ($LASTEXITCODE -eq 0 -and $value -match '^\d+$') {
            if ($appPids[$serial] -and $appPids[$serial] -ne $value) { throw "PID mismatch at $stage" }
            $appPids[$serial] = $value
            "$(Get-Date -Format o) $serial pid=$value $stage" | Tee-Object -FilePath "$logs/stages.log" -Append
            return
        }
        Start-Sleep -Milliseconds 150
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "$serial timed out at $stage"
}
function Send-Stage([string]$serial, [string]$stage) {
    adb -s $serial shell run-as $package touch "cache/$run-$stage"
    if ($LASTEXITCODE) { throw "Cannot signal $stage on $serial" }
}
function Assert-TestPassed([string]$serial) {
    $processes[$serial].WaitForExit()
    $output = Get-Content "$logs/$serial.out" -Raw
    if ($processes[$serial].ExitCode -ne 0 -or !$output -or $output -notmatch 'OK \(1 test\)') {
        throw "$serial failed: inspect $logs"
    }
}
foreach ($serial in $devices) {
    if ($AuthoritativeRestore) {
        $expectedAvd = if ($serial -eq $Watch) { 'MWA_Wear_API35' } else { 'MWA_Phone_API35' }
        if ((adb -s $serial shell getprop ro.boot.qemu.avd_name) -ne $expectedAvd) { throw "Expected $expectedAvd on $serial" }
    }
    $kind = adb -s $serial shell getprop ro.build.characteristics
    if ((adb -s $serial shell getprop ro.kernel.qemu) -ne '1' -or ($kind -match 'watch') -ne ($serial -eq $Watch)) {
        throw "Unexpected emulator: $serial"
    }
    $existing = adb -s $serial shell pm list packages $package
    if ($LASTEXITCODE -or $existing) { throw "Requires a fresh $package namespace on $serial" }
    $pair = (adb -s $serial shell am broadcast -a com.google.android.gms.wearable.EMULATOR --es operation get-pairing-status) -join ' '
    if ($pair -notmatch 'Local:\[([^\]]+)\]') { throw "Missing node ID for $serial" }
    $peers[$serial] = $Matches[1]
    if ($pair -notmatch 'Peer:\[[^,]+,true,true\]') { throw "$serial is not online and paired" }
}
if (!$pair.Contains("Peer:[$($peers[$Phone]),true,true]")) { throw "Watch not paired to requested phone" }
Push-Location $root
try {
    $abiArgs = @(Get-EmulatorAbiGradleArgument -Serials $devices)
    & (Get-GradleWrapperPath -RepoRoot $root) -I scripts/recurring_live.gradle @abiArgs `
        :mobile:assembleDebug :wearos:assembleDebug :mobile:assembleDebugAndroidTest :wearos:assembleDebugAndroidTest `
        *> "$logs/build.log"
    if ($LASTEXITCODE) { throw "Build failed: inspect $logs/build.log" }
    $aapt = Get-ChildItem "$env:ANDROID_HOME/build-tools/*/$(Get-NativeExecutableName "aapt")" | Sort-Object FullName | Select-Object -Last 1
    foreach ($serial in $devices) {
        $module = if ($serial -eq $Watch) { 'wearos' } else { 'mobile' }
        foreach ($test in @($false, $true)) {
            $id = if ($test) { "$package.test" } else { $package }
            $apk = if ($test) { "androidTest/debug/$module-debug-androidTest.apk" } else { "debug/$module-debug.apk" }
            $path = "$(Get-AndroidApkRoot -Module $module -AbiArgs $abiArgs)/$apk"
            $badging = (& $aapt.FullName dump badging $path)[0]
            if (!$badging.StartsWith("package: name='$id'")) { throw "Unexpected APK: $badging" }
            adb -s $serial install -t $path
            if ($LASTEXITCODE) { throw "Install failed: $id on $serial" }
            $installed += @{serial=$serial; id=$id}
        }
    }
    $phoneTest = if ($AuthoritativeRestore) { 'PhoneAuthoritativeRestoreE2ETest#restoreAndSync' } else { 'RecurringCrossDevicePhoneSyncE2ETest#continuousRecurringSync' }
    $wearClass = if ($AuthoritativeRestore) { 'WearAuthoritativeRestoreE2ETest' } else { 'WearRecurringCrossDeviceHistoryProducerE2ETest' }
    $wearMethod = if ($AuthoritativeRestore) { 'restoreAndSync' } else { 'continuousRecurringSync' }
    foreach ($serial in $devices) {
        $exe = if ($serial -eq $Phone) { 'adb' } else { 'pwsh' }
        $arguments = if ($serial -eq $Phone) {
            @('-s',$serial,'shell','am','instrument','-w','-r','-e','class',
              "com.gabstra.myworkoutassistant.e2e.$phoneTest",
              '-e','run_id',$run,"$package.test/androidx.test.runner.AndroidJUnitRunner")
        } else {
            @('-NoProfile','-File','scripts/run_wear_e2e.ps1','-WearEmulatorSerial',$Watch,
              '-TestClass',$wearClass,'-TestMethod',$wearMethod,
              '-SkipAssemble','-SkipInstall','-RecurringLivePackage','-StartEmulatorIfNeeded:$false',
              '-InstrumentationExtras',"run_id=$run")
        }
        $processes[$serial] = Start-Process $exe -ArgumentList $arguments -PassThru @hiddenWindow -WorkingDirectory $root `
            -RedirectStandardOutput "$logs/$serial.out" -RedirectStandardError "$logs/$serial.err"
    }
    Wait-Stage $Phone ready
    Wait-Stage $Watch ready
    Send-Stage $Phone start
    if ($AuthoritativeRestore) {
        Wait-Stage $Phone committed
        Send-Stage $Watch committed
        Wait-Stage $Watch verified
        Send-Stage $Phone verified
        Assert-TestPassed $Phone
        Send-Stage $Watch finish
        Assert-TestPassed $Watch
        Write-Host "Verified restored history and retained watch-only completion on both devices."
        return
    }
    Wait-Stage $Phone push
    Send-Stage $Watch start
    Send-Stage $Phone overlap
    Wait-Stage $Watch replayed
    foreach ($serial in $devices) {
        adb -s $serial shell input keyevent KEYCODE_WAKEUP
        adb -s $serial shell pm grant $package android.permission.POST_NOTIFICATIONS
        adb -s $serial shell am start -W -n "$package/com.gabstra.myworkoutassistant.MainActivity"
        if ($LASTEXITCODE) { throw "Cannot open sync UI on $serial" }
    }
    Start-Sleep -Seconds 3
    foreach ($serial in $devices) {
        1..5 | ForEach-Object {
            $before = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
            $deviceMs = [long](adb -s $serial shell date '+%s%3N')
            $after = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
            "$serial,$before,$deviceMs,$after" | Add-Content "$logs/clocks.csv"
        }
    }
    foreach ($serial in $devices) {
        $size = if ($serial -eq $Watch) { '448x448' } else { '540x1200' }
        $recorders[$serial] = Start-Process adb -ArgumentList @('-s',$serial,'shell','screenrecord',
            '--size',$size,'--time-limit','32','--bit-rate','2000000',"/data/local/tmp/$run.mp4") `
            -PassThru @hiddenWindow -RedirectStandardError "$logs/$serial-record.err"
    }
    Start-Sleep -Milliseconds 600
    Send-Stage $Phone replayed
    Wait-Stage $Phone committed
    Send-Stage $Watch committed
    Wait-Stage $Watch verified
    $watchLog = adb -s $Watch logcat -d --pid=$($appPids[$Watch]) -s DataLayerSync
    $phoneLog = adb -s $Phone logcat -d --pid=$($appPids[$Phone]) -s DataLayerSync
    $acks = $phoneLog | Select-String 'Acknowledged displayed phase=PROCESSING transaction=([a-f0-9-]+)' |
        ForEach-Object { $_.Matches[0].Groups[1].Value } | Sort-Object -Unique
    if (($watchLog -match 'Phone did not acknowledge displayed phase') -or @($acks).Count -lt 2) {
        throw "Missing manual sync display receipt. Inspect $logs"
    }
    foreach ($serial in $devices) {
        $recorders[$serial].WaitForExit()
        adb -s $serial pull "/data/local/tmp/$run.mp4" "$logs/$serial.mp4"
        if ($LASTEXITCODE) { throw "Cannot capture $serial" }
        adb -s $serial shell rm "/data/local/tmp/$run.mp4"
    }
    Send-Stage $Phone verified
    Assert-TestPassed $Phone
    Send-Stage $Watch finish
    Assert-TestPassed $Watch
    foreach ($serial in $devices) {
        adb -s $serial logcat -d --pid=$($appPids[$serial]) > "$logs/$serial.log"
    }
    & "$PSScriptRoot/measure_recurring_sync_ui.ps1" -Logs $logs -Phone $Phone -Watch $Watch
    Write-Host "Both directions and follow-up verified without restart. Phone=$($appPids[$Phone]) Wear=$($appPids[$Watch])"
} finally {
    foreach ($serial in $devices) {
        if ($appPids[$serial] -and !(Test-Path "$logs/$serial.log")) { adb -s $serial logcat -d --pid=$($appPids[$serial]) > "$logs/$serial.log" }
    }
    foreach ($item in $installed) { adb -s $item.serial uninstall $item.id | Out-Null }
    Pop-Location
}
