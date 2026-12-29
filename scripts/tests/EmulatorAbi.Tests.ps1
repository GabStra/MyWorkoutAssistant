# Run with pwsh -NoProfile -File scripts/tests/EmulatorAbi.Tests.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../android_environment.ps1')

function Invoke-TestAdb {
    if ($args[0] -ne '-s' -or ($args[2..4] -join ' ') -ne 'shell getprop ro.product.cpu.abi') {
        throw 'Unexpected adb command'
    }
    $script:probes++
    $global:LASTEXITCODE = 0
    switch ($args[1]) {
        'emulator-5554' { 'x86_64' }
        'emulator-5556' { 'arm64-v8a' }
        'emulator-5558' { 'x86_64' }
        'emulator-5560' { 'unknown' }
        'emulator-5562' { $global:LASTEXITCODE = 1; 'x86_64' }
        default { throw 'Device unavailable' }
    }
}

function Assert-AbiArgument([string[]]$Devices, [string]$Expected, [string]$BuildType = 'debug') {
    $result = @(Get-EmulatorAbiGradleArgument -Serials $Devices -BuildType $BuildType -AdbPath Invoke-TestAdb)
    if (($result -join ' ') -cne $Expected) {
        throw "Unexpected Gradle arguments for $BuildType on $Devices [$result]"
    }
}

$script:probes = 0
Assert-AbiArgument 'emulator-5554' '' 'release'
Assert-AbiArgument 'physical-device' ''
if ($script:probes -ne 0) { throw 'Physical and release builds must skip adb probes' }
Assert-AbiArgument 'emulator-5554' '-Pandroid.injected.build.abi=x86_64'
Assert-AbiArgument 'emulator-5556' '-Pandroid.injected.build.abi=arm64-v8a'
Assert-AbiArgument @('emulator-5554','emulator-5558') '-Pandroid.injected.build.abi=x86_64'
Assert-AbiArgument @('emulator-5554','emulator-5556') ''
Assert-AbiArgument 'emulator-5560' ''
Assert-AbiArgument 'emulator-5562' ''
Assert-AbiArgument 'emulator-5564' ''
Write-Host 'All 9 emulator ABI checks passed.'

$targeted = @(Get-EmulatorAbiGradleArgument -Serials emulator-5554 -AdbPath Invoke-TestAdb)
foreach ($module in @('wearos','mobile')) {
    if ((Get-AndroidApkRoot -Module $module -AbiArgs $targeted) -ne "$module/build/intermediates/apk") {
        throw "$module would install a stale universal APK"
    }
    if ((Get-AndroidApkRoot -Module $module -AbiArgs @()) -ne "$module/build/outputs/apk") {
        throw "$module would install an emulator APK for a universal build"
    }
}
Write-Host 'Both APK paths verified for both modules.'
