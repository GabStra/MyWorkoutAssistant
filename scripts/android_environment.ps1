# Shared Android/Gradle environment repair for E2E entry points.
#
# E2E scripts may be launched from a long-lived host process whose inherited
# environment still points at a drive that has since been removed or renamed.
# Only such stale values are corrected here. Valid explicit paths and saved
# user settings are preserved, and no drive letter is hardcoded.

function Get-AndroidSdkToolPath {
    # Builds <sdk>/<folder>/<tool> with the host's separator and executable suffix.
    param(
        [Parameter(Mandatory)][string]$SdkRoot,
        [Parameter(Mandatory)][string]$Folder,
        [Parameter(Mandatory)][string]$Tool
    )

    $isWindowsHost = [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT
    $fileName = if ($isWindowsHost) { "$Tool.exe" } else { $Tool }
    return Join-Path (Join-Path $SdkRoot $Folder) $fileName
}

function Get-GradleWrapperPath {
    param([Parameter(Mandatory)][string]$RepoRoot)

    $isWindowsHost = [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT
    return Join-Path $RepoRoot $(if ($isWindowsHost) { "gradlew.bat" } else { "gradlew" })
}

# Restrict only targeted debug installs. A single Gradle invocation shares one ABI
# across modules, so mixed devices and failed probes need a universal APK.
function Get-EmulatorAbiGradleArgument {
    param(
        [Parameter(Mandatory)][string[]]$Serials,
        [string]$BuildType = "debug",
        [string]$AdbPath = "adb"
    )

    if ($BuildType -ne "debug") { return }
    $target = $null
    foreach ($serial in $Serials) {
        if ($serial -notmatch '^emulator-\d+$') { return }
        try {
            $abi = ((& $AdbPath -s $serial shell getprop ro.product.cpu.abi 2>$null) -join "").Trim()
            if ($LASTEXITCODE -ne 0 -or $abi -cnotin @("x86", "x86_64", "arm64-v8a", "armeabi-v7a")) { return }
        } catch {
            return
        }
        if ($target -and $target -ne $abi) { return }
        $target = $abi
    }
    if ($target) { return "-Pandroid.injected.build.abi=$target" }
}

# AGP puts injected builds under intermediates and leaves older universal APKs in outputs.
# Only allow falling back to an existing universal build when assembly was explicitly skipped.
function Get-AndroidApkRoot {
    param(
        [Parameter(Mandatory)][string]$Module,
        [string[]]$AbiArgs,
        [switch]$Reuse
    )

    $targeted = "$Module/build/intermediates/apk"
    if ($AbiArgs.Count -and (!$Reuse -or (Test-Path "$targeted/debug/$Module-debug.apk"))) {
        return $targeted
    }
    return "$Module/build/outputs/apk"
}

function Get-EmulatorQemuProcesses {
    # Returns ProcessId/CommandLine for the emulator's qemu processes on any host.
    if ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT) {
        return @(Get-CimInstance Win32_Process -Filter "Name='qemu-system-x86_64-headless.exe'" `
            -Property ProcessId, CommandLine)
    }
    $processes = [System.Collections.Generic.List[object]]::new()
    foreach ($commandFile in (Get-ChildItem -Path /proc -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^\d+$' } |
            ForEach-Object { Join-Path $_.FullName "cmdline" })) {
        try {
            $commandLine = ([System.IO.File]::ReadAllText($commandFile)) -replace "`0", " "
        } catch {
            continue
        }
        if ($commandLine -match '(^|/)qemu-system-x86_64(-headless)?\s') {
            $processes.Add([pscustomobject]@{
                ProcessId = [int](Split-Path -Leaf (Split-Path -Parent $commandFile))
                CommandLine = $commandLine.Trim()
            })
        }
    }
    return @($processes)
}

function Get-DefaultAndroidSdkLocations {
    $locations = [System.Collections.Generic.List[string]]::new()
    if ($env:LOCALAPPDATA) {
        $locations.Add((Join-Path (Join-Path $env:LOCALAPPDATA "Android") "Sdk"))
    }
    $homeDirectory = [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
    if ($homeDirectory) {
        $locations.Add((Join-Path (Join-Path $homeDirectory "Android") "Sdk"))
    }
    return @($locations)
}

function Get-ProcessEnvironmentVariable {
    param([Parameter(Mandatory)][string]$Name)

    return [Environment]::GetEnvironmentVariable($Name, [EnvironmentVariableTarget]::Process)
}

function Get-SavedUserEnvironmentVariable {
    param([Parameter(Mandatory)][string]$Name)

    return [Environment]::GetEnvironmentVariable($Name, [EnvironmentVariableTarget]::User)
}

function Set-ProcessEnvironmentVariable {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Value
    )

    [Environment]::SetEnvironmentVariable($Name, $Value, [EnvironmentVariableTarget]::Process)
}

function Remove-ProcessEnvironmentVariable {
    param([Parameter(Mandatory)][string]$Name)

    [Environment]::SetEnvironmentVariable($Name, $null, [EnvironmentVariableTarget]::Process)
}

function Test-MissingVolumePath {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not [System.IO.Path]::IsPathRooted($Path)) {
        return $false
    }

    $qualifier = Split-Path -Qualifier -Path $Path -ErrorAction SilentlyContinue
    if ([string]::IsNullOrWhiteSpace($qualifier)) {
        return $false
    }

    $volumeRoot = if ($qualifier.EndsWith("\")) { $qualifier } else { "$qualifier\" }
    return -not (Test-Path -LiteralPath $volumeRoot)
}

function Test-UsableDirectoryPath {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path)) {
        return $false
    }
    return Test-Path -LiteralPath $Path -PathType Container
}

function Test-UsableVolumePath {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not [System.IO.Path]::IsPathRooted($Path)) {
        return $false
    }
    return -not (Test-MissingVolumePath -Path $Path)
}

function Test-AndroidSdkRoot {
    param(
        [string]$Path,
        [switch]$RequireEmulator
    )

    if ([string]::IsNullOrWhiteSpace($Path)) {
        return $false
    }

    $adbPath = Get-AndroidSdkToolPath -SdkRoot $Path -Folder "platform-tools" -Tool "adb"
    if (-not (Test-Path -LiteralPath $adbPath -PathType Leaf)) {
        return $false
    }

    if ($RequireEmulator) {
        $emulatorPath = Get-AndroidSdkToolPath -SdkRoot $Path -Folder "emulator" -Tool "emulator"
        if (-not (Test-Path -LiteralPath $emulatorPath -PathType Leaf)) {
            return $false
        }
    }

    return $true
}

function Get-LocalPropertiesSdkDir {
    param([Parameter(Mandatory)][string]$RepoRoot)

    $localPropertiesPath = Join-Path $RepoRoot "local.properties"
    if (-not (Test-Path -LiteralPath $localPropertiesPath -PathType Leaf)) {
        return $null
    }

    $sdkDirLine = Get-Content -LiteralPath $localPropertiesPath |
        Where-Object { $_ -match '^\s*sdk\.dir=' } |
        Select-Object -First 1
    if (-not $sdkDirLine) {
        return $null
    }

    $rawPath = $sdkDirLine.Substring($sdkDirLine.IndexOf('=') + 1).Trim()
    if ([string]::IsNullOrWhiteSpace($rawPath)) {
        return $null
    }

    return $rawPath.Replace('\:', ':').Replace('\\', '\')
}

function Get-AndroidSdkRoot {
    param(
        [Parameter(Mandatory)][string]$RepoRoot,
        [switch]$RequireEmulator
    )

    $candidates = [System.Collections.Generic.List[string]]::new()
    $addCandidate = {
        param($value)
        if (-not [string]::IsNullOrWhiteSpace([string]$value)) {
            $candidates.Add([string]$value)
        }
    }

    # local.properties is the authoritative SDK selection used by Gradle/AGP.
    & $addCandidate (Get-LocalPropertiesSdkDir -RepoRoot $RepoRoot)
    & $addCandidate (Get-ProcessEnvironmentVariable -Name "ANDROID_SDK_ROOT")
    & $addCandidate (Get-ProcessEnvironmentVariable -Name "ANDROID_HOME")
    & $addCandidate (Get-SavedUserEnvironmentVariable -Name "ANDROID_SDK_ROOT")
    & $addCandidate (Get-SavedUserEnvironmentVariable -Name "ANDROID_HOME")
    foreach ($defaultLocation in (Get-DefaultAndroidSdkLocations)) {
        & $addCandidate $defaultLocation
    }

    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (Test-AndroidSdkRoot -Path $candidate -RequireEmulator:$RequireEmulator) {
            return $candidate
        }
    }

    return $null
}

function Resolve-AndroidAdbPath {
    param([Parameter(Mandatory)][string]$RepoRoot)

    $sdkRoot = Get-AndroidSdkRoot -RepoRoot $RepoRoot
    if ($sdkRoot) {
        return Get-AndroidSdkToolPath -SdkRoot $sdkRoot -Folder "platform-tools" -Tool "adb"
    }

    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    return $null
}

function Resolve-AndroidEmulatorPath {
    param([Parameter(Mandatory)][string]$RepoRoot)

    $sdkRoot = Get-AndroidSdkRoot -RepoRoot $RepoRoot -RequireEmulator
    if ($sdkRoot) {
        return Get-AndroidSdkToolPath -SdkRoot $sdkRoot -Folder "emulator" -Tool "emulator"
    }

    $cmd = Get-Command emulator -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    return $null
}

function Repair-InheritedEnvironmentVariable {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][scriptblock]$TestCandidate,
        [object[]]$FallbackCandidates = @(),
        [switch]$KeepWhenNoUsableFallback
    )

    $current = Get-ProcessEnvironmentVariable -Name $Name
    $result = [PSCustomObject]@{
        Name = $Name
        Previous = $current
        Value = $current
        Changed = $false
        Reason = $null
    }

    # Preserve valid explicit values, including directories that do not exist yet
    # but live on an available volume (Gradle/AVD can create them).
    if ([string]::IsNullOrWhiteSpace($current) -or -not (Test-MissingVolumePath -Path $current)) {
        return $result
    }

    $fallback = $null
    foreach ($candidate in $FallbackCandidates) {
        $candidateValue = [string]$candidate
        if ([string]::IsNullOrWhiteSpace($candidateValue) -or $candidateValue -eq $current) {
            continue
        }
        if (& $TestCandidate $candidateValue) {
            $fallback = $candidateValue
            break
        }
    }

    if ($fallback) {
        Set-ProcessEnvironmentVariable -Name $Name -Value $fallback
        $result.Value = $fallback
        $result.Changed = $true
        $result.Reason = "replaced stale missing-volume path"
        return $result
    }

    if (-not $KeepWhenNoUsableFallback) {
        Remove-ProcessEnvironmentVariable -Name $Name
        $result.Value = $null
        $result.Changed = $true
        $result.Reason = "removed stale missing-volume path"
    }

    return $result
}

function Initialize-AndroidE2EEnvironment {
    param([Parameter(Mandatory)][string]$RepoRoot)

    $changes = [System.Collections.Generic.List[object]]::new()
    $localSdkRoot = Get-LocalPropertiesSdkDir -RepoRoot $RepoRoot
    $localAppDataSdkRoot = Get-DefaultAndroidSdkLocations | Where-Object { Test-AndroidSdkRoot -Path $_ } | Select-Object -First 1

    $sdkCandidateValidator = { param($value) Test-AndroidSdkRoot -Path $value }
    $sdkFallbacksByVariable = @{
        ANDROID_SDK_ROOT = @(
            (Get-ProcessEnvironmentVariable -Name "ANDROID_HOME"),
            (Get-SavedUserEnvironmentVariable -Name "ANDROID_SDK_ROOT"),
            (Get-SavedUserEnvironmentVariable -Name "ANDROID_HOME"),
            $localSdkRoot,
            $localAppDataSdkRoot
        )
        ANDROID_HOME = @(
            (Get-ProcessEnvironmentVariable -Name "ANDROID_SDK_ROOT"),
            (Get-SavedUserEnvironmentVariable -Name "ANDROID_HOME"),
            (Get-SavedUserEnvironmentVariable -Name "ANDROID_SDK_ROOT"),
            $localSdkRoot,
            $localAppDataSdkRoot
        )
    }
    foreach ($name in @("ANDROID_SDK_ROOT", "ANDROID_HOME")) {
        $changes.Add((Repair-InheritedEnvironmentVariable `
            -Name $name `
            -TestCandidate $sdkCandidateValidator `
            -FallbackCandidates $sdkFallbacksByVariable[$name]))
    }

    $savedAvdHome = Get-SavedUserEnvironmentVariable -Name "ANDROID_AVD_HOME"
    $profileDirectory = [Environment]::GetFolderPath([Environment+SpecialFolder]::UserProfile)
    $defaultAvdHome = if ($profileDirectory) {
        Join-Path (Join-Path $profileDirectory ".android") "avd"
    } else {
        $null
    }
    $changes.Add((Repair-InheritedEnvironmentVariable `
        -Name "ANDROID_AVD_HOME" `
        -TestCandidate { param($value) Test-UsableDirectoryPath -Path $value } `
        -FallbackCandidates @($savedAvdHome, $defaultAvdHome)))

    $savedGradleUserHome = Get-SavedUserEnvironmentVariable -Name "GRADLE_USER_HOME"
    $changes.Add((Repair-InheritedEnvironmentVariable `
        -Name "GRADLE_USER_HOME" `
        -TestCandidate { param($value) Test-UsableVolumePath -Path $value } `
        -FallbackCandidates @($savedGradleUserHome)))

    foreach ($change in $changes) {
        if (-not $change.Changed) {
            continue
        }

        if ($change.Value) {
            Write-Host "Repaired stale $($change.Name): '$($change.Previous)' -> '$($change.Value)'" -ForegroundColor Yellow
        } else {
            Write-Host "Removed stale $($change.Name): '$($change.Previous)'" -ForegroundColor Yellow
        }
    }

    return @($changes)
}
