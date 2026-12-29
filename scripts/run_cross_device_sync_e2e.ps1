Param(
    [string]$WearTestClass = "WearCrossDeviceSyncProducerE2ETest",
    [string]$WearPhoneToWatchHistoryTestClass = "PhoneToWearWorkoutHistorySyncVerificationE2ETest",
    [string]$WearPhoneToWatchMovementVisibilityTestClass = "PhoneToWearMovementVisibilityE2ETest",
    [string]$WearVsLastComparisonTestClass = "PhoneToWearVsLastComparisonE2ETest",
    [string]$MobilePrepTestClass = "com.gabstra.myworkoutassistant.e2e.PhoneSyncPreparationTest",
    [string]$MobileAcknowledgedProgressTestClass = "com.gabstra.myworkoutassistant.e2e.PhoneToWearAcknowledgedProgressE2ETest",
    [string]$MobileResetTestClass = "com.gabstra.myworkoutassistant.e2e.PhoneSyncResetStateTest",
    [string]$MobileObserverTestClass = "com.gabstra.myworkoutassistant.e2e.WorkoutIntermediateSyncObservationTest",
    [string]$MobileTestClass = "com.gabstra.myworkoutassistant.e2e.WorkoutSyncVerificationTest",
    [string]$MobileTestMethod,
    [string]$ExpectedWorkoutName = "Cross Device Sync Workout",
    [string]$MobileBackupPath,
    [string]$AppPackage = "com.gabstra.myworkoutassistant.debug",
    [string]$WearEmulatorSerial,
    [string]$PhoneEmulatorSerial,
    [switch]$StartEmulatorIfNeeded = $true,
    [string]$WearAvdName,
    [string]$PhoneAvdName,
    [switch]$CleanInstallApps = $false,
    [switch]$SkipWearToPhonePhase = $false,
    [switch]$MovementVisibilityOnly = $false,
    [switch]$SkipWearRebuildAfterFirstRun = $true,
    [switch]$SkipBuildAndInstall = $false,
    [switch]$FastTimeoutProfile = $false,
    [switch]$VerifyMissingWearAppGuard = $false,
    [switch]$InjectEmulatorGpsDuringWearProducer = $false,
    [switch]$UseWearGpsInjectionMarkers = $false,
    [switch]$RevokeWearLocationPermissionsBeforeProducer = $false,
    [switch]$RecurringIsolatedMode = $false,
    [switch]$RecurringLiveMode = $false,
    [switch]$AuthoritativeRestoreMode = $false,
    [switch]$IsolatedPairedMode = $false,
    [switch]$RealCompletionIsolatedMode = $false,
    [switch]$ReviewCorrectionIsolatedMode = $false,
    [switch]$EndpointAckIsolatedMode = $false,
    [string]$RecurringRunId,
    [string]$WearTestMethod,
    [string]$TimingOutputPath,
    [string]$IsolatedApkDirectory
)

$ErrorActionPreference = "Stop"
$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent $scriptRoot

. (Join-Path $scriptRoot "android_environment.ps1")
Initialize-AndroidE2EEnvironment -RepoRoot $repoRoot | Out-Null

if ($RecurringLiveMode -or $AuthoritativeRestoreMode) {
    & (Join-Path $scriptRoot 'run_recurring_live_sync.ps1') -Phone $PhoneEmulatorSerial -Watch $WearEmulatorSerial -AuthoritativeRestore:$AuthoritativeRestoreMode
    return
}

# The general cross-device scenario below intentionally resets device history and may uninstall
# apps on retry. Recurring-data verification uses a separate emulator-only path that preserves
# all device app data and cleans only its run-scoped profile/rows.
if ($ReviewCorrectionIsolatedMode -or $IsolatedPairedMode -or $RealCompletionIsolatedMode -or $EndpointAckIsolatedMode) {
    if ($AppPackage -ne 'com.gabstra.myworkoutassistant.syncsafe' -or !$PhoneEmulatorSerial -or !$WearEmulatorSerial -or !$PhoneAvdName -or !$WearAvdName) {
        throw 'Isolated paired mode requires the syncsafe package and explicit emulator serials and AVD names.'
    }
    if ($CleanInstallApps -or $VerifyMissingWearAppGuard -or $MobileBackupPath) { throw 'Reset or backup options are not allowed in isolated paired mode.' }
    $adbPath = Resolve-AndroidAdbPath -RepoRoot $repoRoot
    if (!$adbPath) { throw 'Android adb is unavailable.' }
    $sdkRoot = Split-Path -Parent (Split-Path -Parent $adbPath)
    $aapt = Get-ChildItem -Path (Join-Path $sdkRoot 'build-tools') -Filter $(if ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT) { 'aapt.exe' } else { 'aapt' }) -Recurse |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    if (!$aapt) { throw 'Android aapt is unavailable to verify APK identity.' }
    $isolatedApkDirectory = if ($IsolatedApkDirectory) { $IsolatedApkDirectory } else { Join-Path $repoRoot 'build/wod_session/isolated-sync-apks' }
    $apks = @(
        @('mobile-debug.apk', $AppPackage),
        @('wearos-debug.apk', $AppPackage),
        @('mobile-debug-androidTest.apk', "$AppPackage.test"),
        @('wearos-debug-androidTest.apk', "$AppPackage.test")
    )
    foreach ($apk in $apks) {
        $path = Join-Path $isolatedApkDirectory $apk[0]
        if (!(Test-Path -LiteralPath $path)) { throw "Missing isolated APK: $path" }
        $badgingLines = @(& $aapt dump badging $path 2>&1)
        $badging = if ($badgingLines.Count -gt 0) { [string]$badgingLines[0] } else { '' }
        if ($LASTEXITCODE -ne 0 -or $badging -notmatch ("^package: name='" + [regex]::Escape($apk[1]) + "'")) {
            throw "Refusing APK with unexpected application ID: $path"
        }
    }
    foreach ($serial in @($PhoneEmulatorSerial, $WearEmulatorSerial)) {
        $existing = & $adbPath -s $serial shell pm list packages $AppPackage
        if ($LASTEXITCODE -ne 0 -or @($existing | Where-Object { $_ -eq "package:$AppPackage" -or $_ -eq "package:$AppPackage.test" }).Count -ne 0) {
            throw "Refusing existing or uninspectable isolated package on $serial."
        }
    }
    if ($EndpointAckIsolatedMode) {
        & pwsh -NoProfile -File (Join-Path $scriptRoot 'run_isolated_endpoint_ack_e2e.ps1') -PhoneEmulatorSerial $PhoneEmulatorSerial -WearEmulatorSerial $WearEmulatorSerial -ExpectedPhoneAvdName $PhoneAvdName -ExpectedWearAvdName $WearAvdName -ApkDirectory $isolatedApkDirectory
    } elseif ($RealCompletionIsolatedMode -or $ReviewCorrectionIsolatedMode) {
        & pwsh -NoProfile -File (Join-Path $scriptRoot 'run_isolated_real_completion_e2e.ps1') -ReviewCorrection:$ReviewCorrectionIsolatedMode -PhoneEmulatorSerial $PhoneEmulatorSerial -WearEmulatorSerial $WearEmulatorSerial -ExpectedPhoneAvdName $PhoneAvdName -ExpectedWearAvdName $WearAvdName -ApkDirectory $isolatedApkDirectory
    } else {
        & pwsh -NoProfile -File (Join-Path $scriptRoot 'run_multi_profile_paired_sync_e2e.ps1') -PhoneEmulatorSerial $PhoneEmulatorSerial -WearEmulatorSerial $WearEmulatorSerial -ExpectedPhoneAvdName $PhoneAvdName -ExpectedWearAvdName $WearAvdName -AppPackage $AppPackage -ApkDirectory $isolatedApkDirectory
    }
    if ($LASTEXITCODE -ne 0) { throw "Isolated paired test failed with exit code $LASTEXITCODE" }
    return
}

if ($RecurringIsolatedMode) {
    if ([string]::IsNullOrWhiteSpace($PhoneEmulatorSerial) -or
        [string]::IsNullOrWhiteSpace($WearEmulatorSerial)) {
        throw "-RecurringIsolatedMode requires explicit -PhoneEmulatorSerial and -WearEmulatorSerial values."
    }
    if ($CleanInstallApps -or $VerifyMissingWearAppGuard -or $RevokeWearLocationPermissionsBeforeProducer -or
        $UseWearGpsInjectionMarkers -or $InjectEmulatorGpsDuringWearProducer -or $MobileBackupPath) {
        throw "-RecurringIsolatedMode cannot be combined with reset, permission, GPS-injection, or backup-staging options."
    }

    $safeScript = Join-Path $scriptRoot "run_recurring_cross_device_sync_e2e.ps1"
    if (-not (Test-Path -LiteralPath $safeScript)) {
        throw "Safe recurring cross-device runner is missing: $safeScript"
    }
    $safeArgs = @(
        "-NoProfile", "-File", $safeScript,
        "-PhoneEmulatorSerial", $PhoneEmulatorSerial,
        "-WearEmulatorSerial", $WearEmulatorSerial,
        "-AppPackage", $AppPackage
    )
    if (-not [string]::IsNullOrWhiteSpace($RecurringRunId)) {
        $safeArgs += @("-RunId", $RecurringRunId)
    }
    & pwsh @safeArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Safe recurring cross-device runner failed with exit code $LASTEXITCODE."
    }
    return
}

$runStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$timings = [ordered]@{}
$timings["startedAtUtc"] = (Get-Date).ToUniversalTime().ToString("o")
$timings["skipWearRebuildAfterFirstRun"] = $SkipWearRebuildAfterFirstRun.IsPresent
$timings["skipBuildAndInstall"] = $SkipBuildAndInstall.IsPresent
$timings["fastTimeoutProfile"] = $FastTimeoutProfile.IsPresent
$timings["movementVisibilityOnly"] = $MovementVisibilityOnly.IsPresent

if ($MovementVisibilityOnly) {
    $MobilePrepTestClass = "com.gabstra.myworkoutassistant.e2e.PhoneToWearZercherMovementPreparationTest"
    $ExpectedWorkoutName = "Zercher Squat Movement Preview"
    $WearPhoneToWatchHistoryTestClass = ""
    $WearPhoneToWatchMovementVisibilityTestClass = "PhoneToWearZercherMovementVisibilityE2ETest"
    $WearVsLastComparisonTestClass = ""
    $SkipWearToPhonePhase = $true
}

$script:AdbPath = Resolve-AndroidAdbPath -RepoRoot $repoRoot
if (-not $script:AdbPath) {
    throw "Could not find adb. Set ANDROID_SDK_ROOT/ANDROID_HOME, ensure local.properties contains sdk.dir, or add adb to PATH."
}
$script:AdbDirectory = Split-Path -Parent $script:AdbPath
if ($env:PATH -notlike "*$script:AdbDirectory*") {
    $env:PATH = "$script:AdbDirectory$([System.IO.Path]::PathSeparator)$env:PATH"
}

function Save-TimingOutput {
    param(
        [hashtable]$timingMap,
        [string]$outputPath
    )

    if ([string]::IsNullOrWhiteSpace($outputPath)) {
        return
    }

    $parent = Split-Path -Parent $outputPath
    if (-not [string]::IsNullOrWhiteSpace($parent) -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }

    $timingMap["endedAtUtc"] = (Get-Date).ToUniversalTime().ToString("o")
    ($timingMap | ConvertTo-Json -Depth 10) | Out-File -FilePath $outputPath -Encoding utf8
    Write-Host "Timing output saved to: $outputPath" -ForegroundColor Green
}

function Get-ConnectedDevices {
    $lines = & adb devices
    $devices = @()
    $lines | Select-Object -Skip 1 | ForEach-Object {
        $line = $_.Trim()
        if ($line -match "^(\S+)\s+(\S+)$") {
            $devices += [PSCustomObject]@{
                Serial = $Matches[1]
                State = $Matches[2]
            }
        }
    }
    return $devices
}

function Get-DeviceCharacteristics([string]$serial) {
    return ((& adb -s $serial shell getprop ro.build.characteristics 2>$null) -join "`n").Trim()
}

function Is-Emulator([string]$serial) {
    return $serial -like "emulator-*"
}

function Get-DeviceKind([string]$serial) {
    $characteristics = Get-DeviceCharacteristics $serial
    if ($characteristics -match "watch") {
        return "watch"
    }
    return "phone"
}

function Get-EmulatorPairingStatus([string]$serial) {
    return (& adb -s $serial shell am broadcast -a com.google.android.gms.wearable.EMULATOR --es operation get-pairing-status 2>&1) -join "`n"
}

function Assert-EmulatorPairingEndpointAvailable([string]$serial, [string]$kind) {
    $status = Get-EmulatorPairingStatus -serial $serial
    if ($status -notmatch "result=1") {
        throw @"
$kind emulator '$serial' does not expose the Wear emulator pairing endpoint.

Pairing status output:
$status

Use a phone AVD/image that supports the Wear OS companion/Data Layer emulator pairing flow, then pair it with the Wear emulator before running this script.
"@
    }

    if ($kind -eq "watch" -and $status -notmatch "Peer:\[[^\]]+,true,true\]") {
        throw @"
Wear emulator '$serial' is not paired to an online phone emulator.

Pairing status output:
$status

Pair the Wear emulator with a compatible phone emulator before running this script.
"@
    }
}

function Resolve-EmulatorPath {
    return Resolve-AndroidEmulatorPath -RepoRoot $repoRoot
}

function Get-ExecutablePath([object]$commandPath) {
    $normalizedPath = if ($commandPath -is [System.Array]) {
        $commandPath -join ""
    } elseif ($commandPath -is [System.Management.Automation.CommandInfo]) {
        $commandPath.Source
    } else {
        [string]$commandPath
    }

    return (Get-Item -LiteralPath $normalizedPath).FullName
}

function Wait-ForEmulatorBoot([string]$serial, [int]$timeoutSeconds = 420) {
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $bootCompleted = ((& adb -s $serial shell getprop sys.boot_completed 2>$null) -join "`n").Trim()
        if ($bootCompleted -eq "1") {
            return $true
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Start-Emulator([string]$deviceKind, [string]$forcedAvdName = $null) {
    $emulatorPath = Resolve-EmulatorPath
    if (-not $emulatorPath) {
        throw "Could not find emulator binary. Set ANDROID_SDK_ROOT/ANDROID_HOME or add emulator to PATH."
    }

    $avds = & (Get-ExecutablePath $emulatorPath) -list-avds
    $avdNameToUse = $forcedAvdName
    if (-not $avdNameToUse) {
        if ($deviceKind -eq "watch") {
            $avdNameToUse = ($avds | Where-Object { $_ -match "wear|watch" } | Select-Object -First 1)
        } else {
            $avdNameToUse = ($avds | Where-Object { $_ -notmatch "wear|watch" } | Select-Object -First 1)
        }
    }

    if (-not $avdNameToUse) {
        throw "No suitable AVD found for kind '$deviceKind'. Create one or pass explicit AVD name."
    }

    Write-Host "Starting $deviceKind emulator AVD: $avdNameToUse" -ForegroundColor Yellow
    $before = @((Get-ConnectedDevices | Where-Object { Is-Emulator $_.Serial }).Serial | Where-Object { $_ })
    Start-Process -FilePath (Get-ExecutablePath $emulatorPath) -ArgumentList @("-avd", $avdNameToUse) | Out-Null

    $deadline = (Get-Date).AddMinutes(10)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        $connected = @(Get-ConnectedDevices | Where-Object { $_.State -eq "device" -and (Is-Emulator $_.Serial) })
        $newDevice = $connected | Where-Object { $_.Serial -notin $before -and (Get-DeviceKind $_.Serial) -eq $deviceKind } | Select-Object -First 1
        if (-not $newDevice) { continue }
        if (Wait-ForEmulatorBoot $newDevice.Serial) {
            return $newDevice.Serial
        }
    }

    throw "Timed out waiting for $deviceKind emulator to boot."
}

function Resolve-EmulatorSerial([string]$preferredSerial, [string]$kind, [string]$avdName) {
    if ($preferredSerial) {
        $devices = Get-ConnectedDevices
        $match = $devices | Where-Object {
            $_.State -eq "device" -and $_.Serial -eq $preferredSerial -and
            (Is-Emulator $_.Serial) -and (Get-DeviceKind $_.Serial) -eq $kind
        } | Select-Object -First 1
        if (-not $match) {
            throw "Provided serial '$preferredSerial' is not a connected $kind emulator."
        }
        return $match.Serial
    }

    $devices = Get-ConnectedDevices
    $running = $devices | Where-Object {
        $_.State -eq "device" -and (Is-Emulator $_.Serial) -and (Get-DeviceKind $_.Serial) -eq $kind
    } | Select-Object -First 1
    if ($running) {
        return $running.Serial
    }

    if ($StartEmulatorIfNeeded) {
        return Start-Emulator -deviceKind $kind -forcedAvdName $avdName
    }

    return $null
}

function Install-WearDebugApp([string]$watchSerial) {
    Write-Host "Building and installing Wear debug app on watch emulator..." -ForegroundColor Cyan
    $abiArgs = @(Get-EmulatorAbiGradleArgument -Serials $watchSerial)
    & (Get-GradleWrapperPath -RepoRoot $repoRoot) :wearos:assembleDebug @abiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to assemble wear debug app."
    }

    $apkRoot = Get-AndroidApkRoot -Module wearos -AbiArgs $abiArgs
    $wearApk = "$apkRoot/debug/wearos-debug.apk"
    if (-not (Test-Path $wearApk)) {
        throw "Wear APK not found at $wearApk"
    }

    & adb -s $watchSerial install -r -t $wearApk | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install wear debug app on $watchSerial"
    }
}

function Uninstall-PackageIfPresent([string]$serial, [string]$packageName) {
    & adb -s $serial uninstall $packageName | Out-Null
}

function Reset-AppInstallState([string]$serial, [string]$appPackage) {
    Write-Host "Uninstalling $appPackage and $appPackage.test on $serial for a clean install..." -ForegroundColor Cyan
    Uninstall-PackageIfPresent -serial $serial -packageName "$appPackage.test"
    Uninstall-PackageIfPresent -serial $serial -packageName $appPackage
}

function Reset-PhoneAppInstallState([string]$serial, [string]$appPackage) {
    Reset-AppInstallState -serial $serial -appPackage $appPackage
    # Old non-debug test packages can keep enough data around to break emulator installs.
    Uninstall-PackageIfPresent -serial $serial -packageName "com.gabstra.myworkoutassistant.test"
}

function Invoke-AdbInstall([string]$serial, [string]$apkPath) {
    $output = & adb -s $serial install -r -t $apkPath 2>&1
    return [PSCustomObject]@{
        Output = $output
        ExitCode = $LASTEXITCODE
    }
}

function Recover-PhoneInstallSpace([string]$serial, [string]$appPackage) {
    Write-Host "Recovering phone install space on $serial before retry..." -ForegroundColor Yellow
    Reset-PhoneAppInstallState -serial $serial -appPackage $appPackage
    & adb -s $serial shell rm -f /data/local/tmp/*.apk | Out-Null
    & adb -s $serial shell pm trim-caches 256G | Out-Null
}

function Install-MobileDebugAndTestApks([string]$phoneSerial) {
    Write-Host "Building and installing mobile debug + androidTest APKs on phone emulator..." -ForegroundColor Cyan
    $abiArgs = @(Get-EmulatorAbiGradleArgument -Serials $phoneSerial)
    & (Get-GradleWrapperPath -RepoRoot $repoRoot) :mobile:assembleDebug :mobile:assembleDebugAndroidTest @abiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to assemble mobile debug/test APKs."
    }

    $apkRoot = Get-AndroidApkRoot -Module mobile -AbiArgs $abiArgs
    $mobileApk = "$apkRoot/debug/mobile-debug.apk"
    $mobileTestApk = "$apkRoot/androidTest/debug/mobile-debug-androidTest.apk"
    if (-not (Test-Path $mobileApk)) {
        throw "Mobile APK not found at $mobileApk"
    }
    if (-not (Test-Path $mobileTestApk)) {
        throw "Mobile test APK not found at $mobileTestApk"
    }

    $mobileInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileApk
    if ($mobileInstall.ExitCode -ne 0) {
        Write-Host "Initial phone app install failed; resetting phone packages and retrying once..." -ForegroundColor Yellow
        if (($mobileInstall.Output -join "`n") -match "INSTALL_FAILED_INSUFFICIENT_STORAGE") {
            Recover-PhoneInstallSpace -serial $phoneSerial -appPackage $AppPackage
        } else {
            Reset-PhoneAppInstallState -serial $phoneSerial -appPackage $AppPackage
        }
        $mobileInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileApk
        if ($mobileInstall.ExitCode -ne 0) {
            $mobileInstall.Output | Out-Host
            throw "Failed to install mobile debug app on $phoneSerial"
        }
    }

    $mobileTestInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileTestApk
    if ($mobileTestInstall.ExitCode -ne 0) {
        Write-Host "Initial phone androidTest install failed; resetting phone packages and retrying once..." -ForegroundColor Yellow
        if (($mobileTestInstall.Output -join "`n") -match "INSTALL_FAILED_INSUFFICIENT_STORAGE") {
            Recover-PhoneInstallSpace -serial $phoneSerial -appPackage $AppPackage
        } else {
            Reset-PhoneAppInstallState -serial $phoneSerial -appPackage $AppPackage
        }
        $mobileInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileApk
        if ($mobileInstall.ExitCode -ne 0) {
            $mobileInstall.Output | Out-Host
            throw "Failed to reinstall mobile debug app on $phoneSerial after reset"
        }
        $mobileTestInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileTestApk
        if ($mobileTestInstall.ExitCode -ne 0) {
            $mobileTestInstall.Output | Out-Host
            throw "Failed to install mobile androidTest APK on $phoneSerial"
        }
    }
}

function Stage-MobileBackupFile([string]$phoneSerial, [string]$appPackage, [string]$backupPath) {
    if ([string]::IsNullOrWhiteSpace($backupPath)) {
        return
    }
    $resolvedBackupPath = (Resolve-Path -LiteralPath $backupPath -ErrorAction Stop).Path
    $backupFileName = Split-Path -Leaf $resolvedBackupPath
    $destinationDir = "/sdcard/Android/data/$appPackage/files"
    $destinationPath = "$destinationDir/$backupFileName"

    Write-Host "Staging mobile backup file for restore dialog: $resolvedBackupPath" -ForegroundColor Cyan
    & adb -s $phoneSerial shell mkdir -p $destinationDir | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create app external files directory on phone emulator."
    }
    & adb -s $phoneSerial push $resolvedBackupPath $destinationPath | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to push backup file to phone emulator at $destinationPath."
    }
}

function Run-MobileInstrumentationClass(
    [string]$phoneSerial,
    [string]$className,
    [string]$appPackage,
    [switch]$fastTimeoutProfile,
    [string[]]$extraInstrumentationArgs = @()
) {
    $instrumentArgs = Get-MobileInstrumentationArguments -phoneSerial $phoneSerial -className $className -appPackage $appPackage -fastTimeoutProfile $fastTimeoutProfile.IsPresent -extraInstrumentationArgs $extraInstrumentationArgs
    Write-Host "Running mobile instrumentation class: $className" -ForegroundColor Cyan
    Write-Host ("adb " + ($instrumentArgs -join " ")) -ForegroundColor Gray
    $instrumentOutput = & adb $instrumentArgs 2>&1
    Assert-MobileInstrumentationResult -className $className -instrumentOutput $instrumentOutput -exitCode $LASTEXITCODE
}

function Get-MobileInstrumentationArguments(
    [string]$phoneSerial,
    [string]$className,
    [string]$appPackage,
    [bool]$fastTimeoutProfile,
    [string[]]$extraInstrumentationArgs = @()
) {
    $runner = "$appPackage.test/androidx.test.runner.AndroidJUnitRunner"
    $instrumentArgs = @("-s", $phoneSerial, "shell", "am", "instrument", "-w", "-r", "-e", "class", $className)
    if ($fastTimeoutProfile) {
        $instrumentArgs += @("-e", "e2e_profile", "fast")
    }
    if ($extraInstrumentationArgs.Count -gt 0) {
        $instrumentArgs += $extraInstrumentationArgs
    }
    $instrumentArgs += $runner
    return $instrumentArgs
}

function Assert-MobileInstrumentationResult {
    param(
        [string]$className,
        [string[]]$instrumentOutput,
        [int]$exitCode
    )

    $instrumentOutput | Out-Host
    $outputText = $instrumentOutput -join "`n"
    $hasOkSummary = $outputText -match "(?m)^OK \("
    $hasFailureMarker = $outputText -match "FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed"
    if ($exitCode -ne 0 -or $hasFailureMarker -or -not $hasOkSummary) {
        throw "Mobile instrumentation failed for class '$className'."
    }
}

function Start-MobileInstrumentationClass(
    [string]$phoneSerial,
    [string]$className,
    [string]$appPackage,
    [bool]$fastTimeoutProfile,
    [string]$stdoutPath,
    [string]$stderrPath,
    [string[]]$extraInstrumentationArgs = @()
) {
    $instrumentArgs = Get-MobileInstrumentationArguments -phoneSerial $phoneSerial -className $className -appPackage $appPackage -fastTimeoutProfile $fastTimeoutProfile -extraInstrumentationArgs $extraInstrumentationArgs
    Write-Host "Starting mobile instrumentation class: $className" -ForegroundColor Cyan
    Write-Host ("adb " + ($instrumentArgs -join " ")) -ForegroundColor Gray
    return Start-Process -FilePath "adb" -ArgumentList $instrumentArgs -NoNewWindow -PassThru -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
}

function Read-InstrumentationOutput([string]$stdoutPath, [string]$stderrPath) {
    $lines = @()
    if (Test-Path $stdoutPath) {
        $lines += Get-Content $stdoutPath
    }
    if (Test-Path $stderrPath) {
        $lines += Get-Content $stderrPath
    }
    return $lines
}

function Test-DeviceOnline([string]$serial) {
    return ((& adb -s $serial get-state 2>$null).Trim() -eq "device")
}

function Test-PackageInstalled([string]$serial, [string]$packageName) {
    $lines = (& adb -s $serial shell pm list packages $packageName 2>$null) -join "`n"
    return $lines -match ("package:{0}(\r?\n|$)" -f [regex]::Escape($packageName))
}

function Assert-DeviceAndPackage([string]$serial, [string]$deviceLabel, [string]$packageName) {
    if (-not (Test-DeviceOnline $serial)) {
        throw "$deviceLabel emulator is not online (serial: $serial)."
    }
    if (-not (Test-PackageInstalled $serial $packageName)) {
        throw "$deviceLabel emulator does not have package '$packageName' installed (serial: $serial)."
    }
}

function Assert-CrossDevicePackageParity([string]$watchSerial, [string]$phoneSerial, [string]$packageName) {
    Assert-DeviceAndPackage -serial $watchSerial -deviceLabel "Wear" -packageName $packageName
    Assert-DeviceAndPackage -serial $phoneSerial -deviceLabel "Phone" -packageName $packageName
}

function Wait-ForWatchWorkoutStoreSync([string]$watchSerial, [string]$appPackage, [string]$expectedWorkoutName, [int]$timeoutSeconds = 60) {
    Write-Host "Waiting for watch workout_store sync (expecting '$expectedWorkoutName')..." -ForegroundColor Cyan
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $json = (& adb -s $watchSerial shell run-as $appPackage cat files/workout_store.json 2>$null) -join "`n"
        # Gson HTML-escapes & in JSON strings; unescape before matching.
        $json = $json.Replace('\u0026', '&')
        if ($json -and $json.Contains($expectedWorkoutName)) {
            Write-Host "Watch workout store contains expected workout." -ForegroundColor Green
            return
        }
        Start-Sleep -Milliseconds 500
    }

    throw "Timed out waiting for watch workout_store.json to contain '$expectedWorkoutName'. Ensure manual pairing is active."
}

function Wait-ForPhoneWorkoutStoreSync([string]$phoneSerial, [string]$appPackage, [string]$expectedWorkoutName, [int]$timeoutSeconds = 60) {
    Write-Host "Waiting for phone workout_store sync (expecting '$expectedWorkoutName')..." -ForegroundColor Cyan
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $json = (& adb -s $phoneSerial shell run-as $appPackage cat files/workout_store.json 2>$null) -join "`n"
        # Gson HTML-escapes & in JSON strings; unescape before matching.
        $json = $json.Replace('\u0026', '&')
        if ($json -and $json.Contains($expectedWorkoutName)) {
            Write-Host "Phone workout store contains expected workout." -ForegroundColor Green
            return
        }
        Start-Sleep -Milliseconds 500
    }

    throw "Timed out waiting for phone workout_store.json to contain '$expectedWorkoutName'."
}

function Bring-PhoneAppToForeground([string]$phoneSerial, [string]$appPackage) {
    Write-Host "Bringing phone app to foreground before Wear producer run..." -ForegroundColor Cyan
    & adb -s $phoneSerial shell monkey -p $appPackage -c android.intent.category.LAUNCHER 1 > $null 2>&1
}

function Ensure-PhonePackageState([string]$phoneSerial) {
    Write-Host "Ensuring phone package state is debug-only for Data Layer routing..." -ForegroundColor Cyan
    & adb -s $phoneSerial uninstall com.gabstra.myworkoutassistant | Out-Null
}

function Reset-WearAppState([string]$watchSerial, [string]$appPackage) {
    Write-Host "Clearing Wear app data for deterministic cross-device state..." -ForegroundColor Cyan
    & adb -s $watchSerial shell pm clear $appPackage | Out-Null
}

function Invoke-WearRunnerClass {
    param(
        [string]$className,
        [string]$watchSerial,
        [string]$timingPath,
        [bool]$skipAssemble,
        [bool]$skipInstall,
        [bool]$fastProfile
    )

    $args = @(
        "-NoProfile",
        "-File",
        (Join-Path $scriptRoot "run_wear_e2e.ps1"),
        "-TestClass",
        $className,
        "-WearEmulatorSerial",
        $watchSerial,
        "-StartEmulatorIfNeeded:`$false",
        "-TimingOutputPath",
        $timingPath
    )

    if ($skipAssemble) {
        $args += "-SkipAssemble"
    }
    if ($skipInstall) {
        $args += "-SkipInstall"
    }
    if ($fastProfile) {
        $args += "-FastTimeoutProfile"
    }

    & pwsh @args
    if ($LASTEXITCODE -ne 0) {
        throw "Wear runner failed for class '$className'."
    }
}

Write-Host "Discovering connected emulators..." -ForegroundColor Cyan

$resolvePhase = [System.Diagnostics.Stopwatch]::StartNew()
$watchSerial = Resolve-EmulatorSerial -preferredSerial $WearEmulatorSerial -kind "watch" -avdName $WearAvdName
$phoneSerial = Resolve-EmulatorSerial -preferredSerial $PhoneEmulatorSerial -kind "phone" -avdName $PhoneAvdName
if (-not $watchSerial -or -not $phoneSerial) {
    throw "Could not find both watch and phone emulators. watch='$watchSerial' phone='$phoneSerial'."
}
$resolvePhase.Stop()
$timings["resolveDeviceSeconds"] = [math]::Round($resolvePhase.Elapsed.TotalSeconds, 3)

Write-Host "Using watch: $watchSerial" -ForegroundColor Green
Write-Host "Using phone: $phoneSerial" -ForegroundColor Green
Write-Host "Required package on both: $AppPackage" -ForegroundColor Green
Assert-EmulatorPairingEndpointAvailable -serial $phoneSerial -kind "phone"
Assert-EmulatorPairingEndpointAvailable -serial $watchSerial -kind "watch"

$logsDir = "wearos/build/e2e-logs"
if (-not (Test-Path $logsDir)) {
    New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
}
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (-not $TimingOutputPath) {
    $TimingOutputPath = Join-Path $logsDir "cross_device_timings_$timestamp.json"
}
$timings["timingOutputPath"] = $TimingOutputPath

if ($SkipBuildAndInstall -and ($CleanInstallApps -or $VerifyMissingWearAppGuard)) {
    throw "-SkipBuildAndInstall cannot be combined with -CleanInstallApps or -VerifyMissingWearAppGuard."
}

$previousAndroidSerial = $env:ANDROID_SERIAL
try {
    $wearInstallPhase = [System.Diagnostics.Stopwatch]::StartNew()
    if ($SkipBuildAndInstall) {
        foreach ($device in @(@("wearos", $watchSerial), @("mobile", $phoneSerial))) {
            $module, $serial = $device
            $abiArgs = @(Get-EmulatorAbiGradleArgument -Serials $serial)
            $apkRoot = Get-AndroidApkRoot -Module $module -AbiArgs $abiArgs -Reuse
            foreach ($apkPath in @("$apkRoot/debug/$module-debug.apk", "$apkRoot/androidTest/debug/$module-debug-androidTest.apk")) {
                if (-not (Test-Path -LiteralPath $apkPath)) {
                    throw "-SkipBuildAndInstall requires existing APK '$apkPath'. Run without the switch to build and install APKs."
                }
            }
        }
        foreach ($packageName in @($AppPackage, "$AppPackage.test")) {
            Assert-DeviceAndPackage -serial $watchSerial -deviceLabel "Wear" -packageName $packageName
            Assert-DeviceAndPackage -serial $phoneSerial -deviceLabel "Phone" -packageName $packageName
        }
        Write-Host "Reusing the installed app and test APKs on both emulators." -ForegroundColor Yellow
    } else {
        if ($CleanInstallApps) {
            Reset-AppInstallState -serial $watchSerial -appPackage $AppPackage
        }
        Install-WearDebugApp -watchSerial $watchSerial
    }
    $wearInstallPhase.Stop()
    $timings["wearBuildInstallSeconds"] = [math]::Round($wearInstallPhase.Elapsed.TotalSeconds, 3)

    Ensure-PhonePackageState -phoneSerial $phoneSerial

    $mobileInstallPhase = [System.Diagnostics.Stopwatch]::StartNew()
    if (-not $SkipBuildAndInstall) {
        if ($CleanInstallApps) {
            Reset-AppInstallState -serial $phoneSerial -appPackage $AppPackage
        }
        Install-MobileDebugAndTestApks -phoneSerial $phoneSerial
    }
    $mobileInstallPhase.Stop()
    $timings["mobileBuildInstallSeconds"] = [math]::Round($mobileInstallPhase.Elapsed.TotalSeconds, 3)
    Stage-MobileBackupFile -phoneSerial $phoneSerial -appPackage $AppPackage -backupPath $MobileBackupPath

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage
    if ($VerifyMissingWearAppGuard) {
        Write-Host "Uninstalling Wear app to verify the phone availability guard..." -ForegroundColor Cyan
        & adb -s $watchSerial uninstall $AppPackage | Out-Host
        Start-Sleep -Seconds 3
        Run-MobileInstrumentationClass `
            -phoneSerial $phoneSerial `
            -className "com.gabstra.myworkoutassistant.e2e.PhoneToWearUnavailableAppE2ETest" `
            -appPackage $AppPackage `
            -fastTimeoutProfile:$FastTimeoutProfile
        Write-Host "Missing Wear app guard verified successfully." -ForegroundColor Green

        Write-Host "Uninstalling phone app to verify the reciprocal Wear availability guard..." -ForegroundColor Cyan
        & adb -s $phoneSerial uninstall $AppPackage | Out-Host
        Start-Sleep -Seconds 3
        Invoke-WearRunnerClass `
            -className "WearToPhoneUnavailableAppE2ETest" `
            -watchSerial $watchSerial `
            -timingPath (Join-Path $logsDir "wear_missing_phone_$timestamp.json") `
            -skipAssemble:$false `
            -skipInstall:$false `
            -fastProfile:$FastTimeoutProfile
        Write-Host "Missing counterpart app guards verified in both directions." -ForegroundColor Green
        return
    }
    Reset-WearAppState -watchSerial $watchSerial -appPackage $AppPackage

    $mobilePrepPhase = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Host "Preparing phone app state (seed workout store + dismiss startup dialogs)..." -ForegroundColor Cyan
    Run-MobileInstrumentationClass -phoneSerial $phoneSerial -className $MobilePrepTestClass -appPackage $AppPackage -fastTimeoutProfile:$FastTimeoutProfile
    $mobilePrepPhase.Stop()
    $timings["mobilePrepInstrumentationSeconds"] = [math]::Round($mobilePrepPhase.Elapsed.TotalSeconds, 3)

    Wait-ForPhoneWorkoutStoreSync -phoneSerial $phoneSerial -appPackage $AppPackage -expectedWorkoutName $ExpectedWorkoutName
    Wait-ForWatchWorkoutStoreSync -watchSerial $watchSerial -appPackage $AppPackage -expectedWorkoutName $ExpectedWorkoutName
    Bring-PhoneAppToForeground -phoneSerial $phoneSerial -appPackage $AppPackage
    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    if (-not [string]::IsNullOrWhiteSpace($MobileAcknowledgedProgressTestClass)) {
        Write-Host "Verifying receiver-acknowledged phone->Wear sync progress and completion..." -ForegroundColor Cyan
        Run-MobileInstrumentationClass -phoneSerial $phoneSerial -className $MobileAcknowledgedProgressTestClass -appPackage $AppPackage -fastTimeoutProfile:$FastTimeoutProfile
    }

    $wearClassTimings = [ordered]@{}
    $skipAssemble = $SkipBuildAndInstall.IsPresent
    $skipInstall = $SkipBuildAndInstall.IsPresent

    if (-not [string]::IsNullOrWhiteSpace($WearPhoneToWatchHistoryTestClass)) {
        Write-Host "Running Wear verification for phone->watch workout history sync..." -ForegroundColor Cyan
        $phase = [System.Diagnostics.Stopwatch]::StartNew()
        Invoke-WearRunnerClass -className $WearPhoneToWatchHistoryTestClass -watchSerial $watchSerial -timingPath (Join-Path $logsDir "wear_phone_to_watch_$timestamp.json") -skipAssemble:$skipAssemble -skipInstall:$skipInstall -fastProfile:$FastTimeoutProfile
        $phase.Stop()
        $wearClassTimings["phoneToWatchSeconds"] = [math]::Round($phase.Elapsed.TotalSeconds, 3)

        if ($SkipWearRebuildAfterFirstRun) {
            $skipAssemble = $true
            $skipInstall = $true
        }
    }

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    if (-not [string]::IsNullOrWhiteSpace($WearPhoneToWatchMovementVisibilityTestClass)) {
        Write-Host "Running Wear movement visibility verification against phone-loaded movement..." -ForegroundColor Cyan
        $phase = [System.Diagnostics.Stopwatch]::StartNew()
        Invoke-WearRunnerClass -className $WearPhoneToWatchMovementVisibilityTestClass -watchSerial $watchSerial -timingPath (Join-Path $logsDir "wear_phone_to_watch_movement_visibility_$timestamp.json") -skipAssemble:$skipAssemble -skipInstall:$skipInstall -fastProfile:$FastTimeoutProfile
        $phase.Stop()
        $wearClassTimings["phoneToWatchMovementVisibilitySeconds"] = [math]::Round($phase.Elapsed.TotalSeconds, 3)

        if ($SkipWearRebuildAfterFirstRun) {
            $skipAssemble = $true
            $skipInstall = $true
        }
    }

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    if (-not [string]::IsNullOrWhiteSpace($WearVsLastComparisonTestClass)) {
        Write-Host "Running Wear VS LAST comparison verification against synced phone history..." -ForegroundColor Cyan
        $phase = [System.Diagnostics.Stopwatch]::StartNew()
        Invoke-WearRunnerClass -className $WearVsLastComparisonTestClass -watchSerial $watchSerial -timingPath (Join-Path $logsDir "wear_vs_last_$timestamp.json") -skipAssemble:$skipAssemble -skipInstall:$skipInstall -fastProfile:$FastTimeoutProfile
        $phase.Stop()
        $wearClassTimings["vsLastSeconds"] = [math]::Round($phase.Elapsed.TotalSeconds, 3)
    }

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    if ($SkipWearToPhonePhase) {
        Write-Host "Skipping Wear producer and mobile verification phase." -ForegroundColor Yellow
        $timings["wearClassTimings"] = $wearClassTimings
        Write-Host "Cross-device sync E2E completed successfully." -ForegroundColor Green
        return
    }

    $mobileResetPhase = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Host "Resetting phone workout history state before Wear producer run..." -ForegroundColor Cyan
    Run-MobileInstrumentationClass -phoneSerial $phoneSerial -className $MobileResetTestClass -appPackage $AppPackage -fastTimeoutProfile:$FastTimeoutProfile
    $mobileResetPhase.Stop()
    $timings["mobileResetInstrumentationSeconds"] = [math]::Round($mobileResetPhase.Elapsed.TotalSeconds, 3)

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    $observerPhase = $null
    $observerProcess = $null
    $observerStdoutPath = $null
    $observerStderrPath = $null
    if (-not [string]::IsNullOrWhiteSpace($MobileObserverTestClass)) {
        $observerStdoutPath = Join-Path $logsDir "mobile_observer_$timestamp.stdout.txt"
        $observerStderrPath = Join-Path $logsDir "mobile_observer_$timestamp.stderr.txt"
        $observerPhase = [System.Diagnostics.Stopwatch]::StartNew()
        $observerProcess = Start-MobileInstrumentationClass `
            -phoneSerial $phoneSerial `
            -className $MobileObserverTestClass `
            -appPackage $AppPackage `
            -fastTimeoutProfile $FastTimeoutProfile.IsPresent `
            -stdoutPath $observerStdoutPath `
            -stderrPath $observerStderrPath `
            -extraInstrumentationArgs @("-e", "cross_device_sync_mode", "observe_live")
        Start-Sleep -Seconds 3
    }

    Write-Host "Running Wear producer E2E test..." -ForegroundColor Cyan
    $producerPhase = [System.Diagnostics.Stopwatch]::StartNew()
    $wearArgs = @(
        "-NoProfile",
        "-File",
        (Join-Path $scriptRoot "run_wear_e2e.ps1"),
        "-TestClass",
        $WearTestClass,
        "-WearEmulatorSerial",
        $watchSerial,
        "-StartEmulatorIfNeeded:`$false",
        "-TimingOutputPath",
        (Join-Path $logsDir "wear_producer_$timestamp.json")
    )
    if ($WearTestClass -eq "WearCrossDeviceSyncProducerE2ETest" -and
        $MobileObserverTestClass -eq "com.gabstra.myworkoutassistant.e2e.WorkoutIntermediateSyncObservationTest") {
        $wearArgs += "-WaitForCheckpointAcknowledgments"
    }
    if ($WearTestMethod) { $wearArgs += @("-TestMethod", $WearTestMethod) }
    # The visibility/verification wear classes read the expected workout name
    # from instrumentation args (WorkoutVisibilityE2ETest); the value can
    # contain spaces and '&', so it travels as one quoted key=value extra.
    $wearArgs += @("-InstrumentationExtras", "expected_workout_name=$ExpectedWorkoutName")
    if ($skipAssemble) { $wearArgs += "-SkipAssemble" }
    if ($skipInstall) { $wearArgs += "-SkipInstall" }
    if ($FastTimeoutProfile) { $wearArgs += "-FastTimeoutProfile" }

    if ($UseWearGpsInjectionMarkers) {
        & adb -s $watchSerial shell appops set $AppPackage android:mock_location allow
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to enable mock GPS locations for the Wear E2E app."
        }
        & adb -s $watchSerial logcat -c
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to clear Wear logcat before GPS injection control started."
        }
    }
    if ($RevokeWearLocationPermissionsBeforeProducer) {
        foreach ($permission in @("android.permission.ACCESS_FINE_LOCATION", "android.permission.ACCESS_COARSE_LOCATION")) {
            & adb -s $watchSerial shell pm revoke $AppPackage $permission
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to revoke Wear permission '$permission' before instrumentation."
            }
            & adb -s $watchSerial shell pm clear-permission-flags $AppPackage $permission user-set user-fixed
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to reset Wear permission prompt state for '$permission'."
            }
        }
    }
    # Start-Process joins raw array elements without quoting on this host, so any
    # value containing spaces or '&' (the expected workout name) must be quoted
    # manually before the child pwsh re-parses the command line.
    $wearCommandLine = ($wearArgs | ForEach-Object {
        $arg = [string]$_
        if ($arg -match '[\s"]') { '"' + ($arg -replace '"', '\"') + '"' } else { $arg }
    }) -join ' '
    $wearProcess = Start-Process -FilePath "pwsh" -ArgumentList $wearCommandLine -NoNewWindow -PassThru -WorkingDirectory $repoRoot
    $lastParityCheck = Get-Date
    $lastGpsFix = [DateTime]::MinValue
    $gpsFixIndex = 0
    $emulatorGpsRoute = @(
        @{ Longitude = -122.084000; Latitude = 37.421900 },
        @{ Longitude = -122.083920; Latitude = 37.421980 },
        @{ Longitude = -122.083830; Latitude = 37.422060 },
        @{ Longitude = -122.083740; Latitude = 37.422140 },
        @{ Longitude = -122.083650; Latitude = 37.422220 },
        @{ Longitude = -122.083560; Latitude = 37.422300 }
    )
    while ((-not $wearProcess.HasExited) -or ($observerProcess -and -not $observerProcess.HasExited)) {
        if ($InjectEmulatorGpsDuringWearProducer -and ((Get-Date) - $lastGpsFix).TotalSeconds -ge 1) {
            $fix = $emulatorGpsRoute[$gpsFixIndex % $emulatorGpsRoute.Count]
            & adb -s $watchSerial emu geo fix $fix.Longitude $fix.Latitude | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to inject emulator GPS fix on $watchSerial."
            }
            $gpsFixIndex++
            $lastGpsFix = Get-Date
        }
        if (((Get-Date) - $lastParityCheck).TotalSeconds -ge 15) {
            Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage
            $lastParityCheck = Get-Date
        }
        Start-Sleep -Milliseconds 750
    }
    if ($wearProcess.ExitCode -ne 0) {
        throw "Wear producer E2E test failed."
    }
    $producerPhase.Stop()
    $wearClassTimings["producerSeconds"] = [math]::Round($producerPhase.Elapsed.TotalSeconds, 3)

    if ($observerProcess) {
        $observerOutput = Read-InstrumentationOutput -stdoutPath $observerStdoutPath -stderrPath $observerStderrPath
        Assert-MobileInstrumentationResult -className $MobileObserverTestClass -instrumentOutput $observerOutput -exitCode $observerProcess.ExitCode
        $observerPhase.Stop()
        $timings["mobileObserverInstrumentationSeconds"] = [math]::Round($observerPhase.Elapsed.TotalSeconds, 3)
    }

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    Write-Host "Running mobile verification instrumentation test..." -ForegroundColor Cyan
    $mobileVerifyPhase = [System.Diagnostics.Stopwatch]::StartNew()
    $mobileVerificationClass = if ($MobileTestMethod) { "$MobileTestClass#$MobileTestMethod" } else { $MobileTestClass }
    Run-MobileInstrumentationClass -phoneSerial $phoneSerial -className $mobileVerificationClass -appPackage $AppPackage -fastTimeoutProfile:$FastTimeoutProfile
    $mobileVerifyPhase.Stop()
    $timings["mobileVerificationInstrumentationSeconds"] = [math]::Round($mobileVerifyPhase.Elapsed.TotalSeconds, 3)

    $timings["wearClassTimings"] = $wearClassTimings

    Write-Host "Cross-device sync E2E completed successfully." -ForegroundColor Green
} finally {
    if ($UseWearGpsInjectionMarkers -and $watchSerial) {
        & adb -s $watchSerial shell appops set $AppPackage android:mock_location default | Out-Null
    }
    $env:ANDROID_SERIAL = $previousAndroidSerial
    $runStopwatch.Stop()
    $timings["totalSeconds"] = [math]::Round($runStopwatch.Elapsed.TotalSeconds, 3)
    Save-TimingOutput -timingMap $timings -outputPath $TimingOutputPath
}
