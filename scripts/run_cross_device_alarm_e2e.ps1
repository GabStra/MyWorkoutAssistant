Param(
    [string]$WearTestClass = "PhoneToWearScheduledAlarmTriggerE2ETest",
    [string]$MobilePrepTestClass = "com.gabstra.myworkoutassistant.e2e.PhoneAlarmSyncPreparationTest",
    [string]$ExpectedWorkoutName = "Alarm Trigger Workout",
    [string]$AppPackage = "com.gabstra.myworkoutassistant.debug",
    [string]$WearEmulatorSerial,
    [string]$PhoneEmulatorSerial,
    [switch]$StartEmulatorIfNeeded = $true,
    [string]$WearAvdName,
    [string]$PhoneAvdName,
    [switch]$FastTimeoutProfile = $false,
    [string]$TimingOutputPath
)

$ErrorActionPreference = "Stop"
$scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $scriptRoot "android_environment.ps1")
$repoRoot = Split-Path -Parent $scriptRoot
$runStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$timings = [ordered]@{}
$timings["startedAtUtc"] = (Get-Date).ToUniversalTime().ToString("o")
$timings["fastTimeoutProfile"] = $FastTimeoutProfile.IsPresent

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

function Resolve-EmulatorPath {
    $candidates = @(
        $env:ANDROID_SDK_ROOT,
        $env:ANDROID_HOME
    ) + @(Get-DefaultAndroidSdkLocations) |
        Where-Object { $_ } |
        ForEach-Object { Get-AndroidSdkToolPath -SdkRoot $_ -Folder "emulator" -Tool "emulator" } |
        Where-Object { $_ -and (Test-Path $_) }

    if ($candidates.Count -gt 0) {
        return $candidates | Select-Object -First 1
    }

    $cmd = Get-Command emulator -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    return $null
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
    Write-Host "Building and installing Wear debug + androidTest APKs on watch emulator..." -ForegroundColor Cyan
    $abiArgs = @(Get-EmulatorAbiGradleArgument -Serials $watchSerial)
    & (Get-GradleWrapperPath -RepoRoot $repoRoot) :wearos:assembleDebug :wearos:assembleDebugAndroidTest @abiArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to assemble wear debug/test APKs."
    }

    $apkRoot = Get-AndroidApkRoot -Module wearos -AbiArgs $abiArgs
    $wearApk = "$apkRoot/debug/wearos-debug.apk"
    $wearTestApk = "$apkRoot/androidTest/debug/wearos-debug-androidTest.apk"
    if (-not (Test-Path $wearApk)) {
        throw "Wear APK not found at $wearApk"
    }
    if (-not (Test-Path $wearTestApk)) {
        throw "Wear test APK not found at $wearTestApk"
    }

    & adb -s $watchSerial install -r -t $wearApk | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install wear debug app on $watchSerial"
    }

    & adb -s $watchSerial install -r -t $wearTestApk | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install wear androidTest APK on $watchSerial"
    }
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

    function Uninstall-PackageIfPresent([string]$serial, [string]$packageName) {
        & adb -s $serial uninstall $packageName | Out-Null
    }

    function Reset-PhoneAppInstallState([string]$serial, [string]$appPackage) {
        Uninstall-PackageIfPresent -serial $serial -packageName "$appPackage.test"
        Uninstall-PackageIfPresent -serial $serial -packageName "com.gabstra.myworkoutassistant.test"
        Uninstall-PackageIfPresent -serial $serial -packageName $appPackage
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

    $mobileInstall = Invoke-AdbInstall -serial $phoneSerial -apkPath $mobileApk
    if ($mobileInstall.ExitCode -ne 0) {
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

function Run-MobileInstrumentationClass(
    [string]$phoneSerial,
    [string]$className,
    [string]$appPackage,
    [switch]$fastTimeoutProfile
) {
    $runner = "$appPackage.test/androidx.test.runner.AndroidJUnitRunner"
    $instrumentArgs = @("-s", $phoneSerial, "shell", "am", "instrument", "-w", "-r", "-e", "class", $className)
    if ($fastTimeoutProfile) {
        $instrumentArgs += @("-e", "e2e_profile", "fast")
    }
    $instrumentArgs += $runner

    Write-Host "Running mobile instrumentation class: $className" -ForegroundColor Cyan
    Write-Host ("adb " + ($instrumentArgs -join " ")) -ForegroundColor Gray
    $instrumentOutput = & adb $instrumentArgs 2>&1
    $instrumentOutput | Out-Host

    $outputText = $instrumentOutput -join "`n"
    $hasOkSummary = $outputText -match "(?m)^OK \("
    $hasFailureMarker = $outputText -match "FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed"
    if ($LASTEXITCODE -ne 0 -or $hasFailureMarker -or -not $hasOkSummary) {
        throw "Mobile instrumentation failed for class '$className'."
    }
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
        if ($json -and $json.Contains($expectedWorkoutName)) {
            Write-Host "Watch workout store contains expected workout." -ForegroundColor Green
            return
        }
        Start-Sleep -Milliseconds 500
    }

    throw "Timed out waiting for watch workout_store.json to contain '$expectedWorkoutName'. Ensure manual pairing is active."
}

function Ensure-PhonePackageState([string]$phoneSerial) {
    Write-Host "Ensuring phone package state is debug-only for Data Layer routing..." -ForegroundColor Cyan
    & adb -s $phoneSerial uninstall com.gabstra.myworkoutassistant | Out-Null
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

$logsDir = "wearos/build/e2e-logs"
if (-not (Test-Path $logsDir)) {
    New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
}
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
if (-not $TimingOutputPath) {
    $TimingOutputPath = Join-Path $logsDir "cross_device_alarm_timings_$timestamp.json"
}
$timings["timingOutputPath"] = $TimingOutputPath

try {
    $wearInstallPhase = [System.Diagnostics.Stopwatch]::StartNew()
    Install-WearDebugApp -watchSerial $watchSerial
    $wearInstallPhase.Stop()
    $timings["wearBuildInstallSeconds"] = [math]::Round($wearInstallPhase.Elapsed.TotalSeconds, 3)

    Ensure-PhonePackageState -phoneSerial $phoneSerial

    $mobileInstallPhase = [System.Diagnostics.Stopwatch]::StartNew()
    Install-MobileDebugAndTestApks -phoneSerial $phoneSerial
    $mobileInstallPhase.Stop()
    $timings["mobileBuildInstallSeconds"] = [math]::Round($mobileInstallPhase.Elapsed.TotalSeconds, 3)

    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    $mobilePrepPhase = [System.Diagnostics.Stopwatch]::StartNew()
    Write-Host "Preparing phone app state for alarm sync..." -ForegroundColor Cyan
    Run-MobileInstrumentationClass -phoneSerial $phoneSerial -className $MobilePrepTestClass -appPackage $AppPackage -fastTimeoutProfile:$FastTimeoutProfile
    $mobilePrepPhase.Stop()
    $timings["mobilePrepInstrumentationSeconds"] = [math]::Round($mobilePrepPhase.Elapsed.TotalSeconds, 3)

    Wait-ForWatchWorkoutStoreSync -watchSerial $watchSerial -appPackage $AppPackage -expectedWorkoutName $ExpectedWorkoutName
    Assert-CrossDevicePackageParity -watchSerial $watchSerial -phoneSerial $phoneSerial -packageName $AppPackage

    Write-Host "Running Wear alarm verification E2E test..." -ForegroundColor Cyan
    $wearPhase = [System.Diagnostics.Stopwatch]::StartNew()
    $wearArgs = @(
        "-NoProfile",
        "-File",
        (Join-Path $scriptRoot "run_wear_e2e.ps1"),
        "-TestClass",
        $WearTestClass,
        "-WearEmulatorSerial",
        $watchSerial,
        "-StartEmulatorIfNeeded:`$false",
        "-SkipAssemble",
        "-SkipInstall",
        "-TimingOutputPath",
        (Join-Path $logsDir "wear_alarm_$timestamp.json")
    )
    if ($FastTimeoutProfile) {
        $wearArgs += "-FastTimeoutProfile"
    }

    & pwsh @wearArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Wear alarm verification E2E test failed."
    }
    $wearPhase.Stop()
    $timings["wearAlarmVerificationSeconds"] = [math]::Round($wearPhase.Elapsed.TotalSeconds, 3)

    Write-Host "Cross-device alarm E2E completed successfully." -ForegroundColor Green
} finally {
    $runStopwatch.Stop()
    $timings["totalSeconds"] = [math]::Round($runStopwatch.Elapsed.TotalSeconds, 3)
    Save-TimingOutput -timingMap $timings -outputPath $TimingOutputPath
}
