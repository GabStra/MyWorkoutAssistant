# Shared Android/Gradle environment repair for E2E entry points.
#
# E2E scripts may be launched from a long-lived host process whose inherited
# environment still points at a drive that has since been removed or renamed.
# Only such stale values are corrected here. Valid explicit paths and saved
# user settings are preserved, and no drive letter is hardcoded.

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

    $adbPath = Join-Path $Path "platform-tools\adb.exe"
    if (-not (Test-Path -LiteralPath $adbPath -PathType Leaf)) {
        return $false
    }

    if ($RequireEmulator) {
        $emulatorPath = Join-Path $Path "emulator\emulator.exe"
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
    if ($env:LOCALAPPDATA) {
        & $addCandidate (Join-Path $env:LOCALAPPDATA "Android\Sdk")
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
        return Join-Path $sdkRoot "platform-tools\adb.exe"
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
        return Join-Path $sdkRoot "emulator\emulator.exe"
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
    $localAppDataSdkRoot = if ($env:LOCALAPPDATA) {
        Join-Path $env:LOCALAPPDATA "Android\Sdk"
    } else {
        $null
    }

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
    $defaultAvdHome = if ($env:USERPROFILE) {
        Join-Path $env:USERPROFILE ".android\avd"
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
