<#
.SYNOPSIS
Observes the real, ungated multi-profile phone/Wear manual sync and compares when each
user-visible sync status is first seen on each device.

.DESCRIPTION
This is a separate runner. It never edits or arms the existing gated harness, never installs,
never clears app data, never uninstalls, and never calls a production debug gate.

Timing evidence:
  * Two child processes sample uiautomator hierarchy in parallel, one per device.
  * Every sample records host monotonic start/end ticks (system-wide Stopwatch timestamps),
    UTC boundaries, the observation window, visible status text, and visible fixture profile.
  * Watch also emits the production `SyncUiPhase` UI-publication log; raw logcat is retained.
  * The analysis resolves profile ids and transaction ids from production lifecycle logs
    (`Applying backup tx=... to profile=...`, start/complete lines) where unambiguous.
  * Overlapping first-seen windows are reported as indistinguishable, never as simultaneous.
  * Phone currently emits no matching UI-publication log, so its publication time is bounded
    only by hierarchy sampling windows. This limitation is written into every report.

Usage:
  pwsh ./scripts/run_multi_profile_ungated_sync_observation_e2e.ps1 `
    -PhoneEmulatorSerial emulator-5554 -WearEmulatorSerial emulator-5556 `
    -ExpectedPhoneAvdName Medium_Phone -ExpectedWearAvdName codex_recurring_sync_20261115

  Analyzer-only replay:
  pwsh ./scripts/run_multi_profile_ungated_sync_observation_e2e.ps1 -Mode analyze `
    -EvidencePath build/wod_session/multi-profile-ungated-sync/<run_id>

  Offline analysis self-test (no adb/device/Gradle):
  pwsh ./scripts/run_multi_profile_ungated_sync_observation_e2e.ps1 -Mode self-test
#> 
[CmdletBinding()]
param(
    [string]$Mode = 'run',
    [ValidatePattern('^emulator-\d+$')][string]$PhoneEmulatorSerial,
    [ValidatePattern('^emulator-\d+$')][string]$WearEmulatorSerial,
    [string]$ExpectedPhoneAvdName = 'Medium_Phone',
    [string]$ExpectedWearAvdName = 'codex_recurring_sync_20261115',
    [string]$AppPackage = 'com.gabstra.myworkoutassistant.debug',
    [ValidatePattern('^[A-Za-z0-9_-]{1,48}$')][string]$RunId,
    [ValidateRange(15, 600)][int]$ObservationTimeoutSeconds = 120,
    [ValidateRange(10, 1000)][int]$SampleIntervalMilliseconds = 25,
    [ValidateRange(5, 120)][int]$AppReadyTimeoutSeconds = 45,
    [string]$AdbPath,
    [string]$EvidenceRoot,
    [string]$EvidencePath,
    [switch]$SamplerWorker,
    [ValidateSet('phone','watch')][string]$SamplerDevice,
    [string]$SamplerSerial,
    [string]$SamplerOutputPath,
    [string]$SamplerStopPath,
    [string]$SamplerEvidenceDir,
    [int]$SamplerTimeoutSeconds = 120,
    [int]$SamplerIntervalMilliseconds = 25,
    [string]$SamplerRunId,
    [string]$SamplerAdbPath
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot "platform_common.ps1")
$hiddenWindow = Get-HiddenWindowParameters
. (Join-Path $PSScriptRoot 'android_environment.ps1')
if (-not $AdbPath) {
    $AdbPath = Resolve-AndroidAdbPath -RepoRoot (Split-Path -Parent $PSScriptRoot)
}
$script:RepoRoot = if ($PSScriptRoot) { Split-Path -Parent $PSScriptRoot } else { (Get-Location).Path }
$script:PhoneTestClass = 'com.gabstra.myworkoutassistant.e2e.MultiProfilePairedSyncE2ETest'
$script:WearTestClass = 'com.gabstra.myworkoutassistant.e2e.MultiProfilePairedSyncWearE2ETest'
$script:ExpectedGatePhases = @('CONNECTING', 'TRANSFERRING', 'PROCESSING', 'COMPLETED')

function Get-UtcNowIso {
    return [DateTimeOffset]::UtcNow.ToString('o')
}

function Get-TicksPerMillisecond {
    return [double][Diagnostics.Stopwatch]::Frequency / 1000.0
}

function Get-MonotonicTicks {
    return [Diagnostics.Stopwatch]::GetTimestamp()
}

function Convert-TicksToMilliseconds {
    param([long]$Ticks, [long]$BaseTicks, [double]$Frequency)
    return ([double]($Ticks - $BaseTicks)) * 1000.0 / $Frequency
}

function Add-JsonLine {
    param([string]$Path, [hashtable]$Record)
    $json = ($Record | ConvertTo-Json -Compress -Depth 8) + "`n"
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($json)
    $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = [IO.FileStream]::new($Path, [IO.FileMode]::Append, [IO.FileAccess]::Write, $share)
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
}

function Read-JsonLines {
    param([string]$Path)
    $result = [System.Collections.Generic.List[object]]::new()
    if (-not (Test-Path -LiteralPath $Path)) { return @() }
    $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = [IO.FileStream]::new($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    try {
        $reader = [IO.StreamReader]::new($stream, [Text.UTF8Encoding]::new($false), $true, 4096, $true)
        try { $text = $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $stream.Dispose() }
    foreach ($line in ($text -split "`n")) {
        $trimmed = $line.Trim()
        if (-not $trimmed) { continue }
        try { $result.Add(($trimmed | ConvertFrom-Json)) } catch { }
    }
    return @($result)
}

function Invoke-Adb {
    param([string]$Serial, [string[]]$Arguments)
    $result = & $AdbPath -s $Serial @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        throw "adb -s $Serial $($Arguments -join ' ') failed (exit=$code): $($result -join "`n")"
    }
    return [pscustomobject]@{ Output = @($result); ExitCode = $code }
}

function Assert-Emulator {
    param([string]$Serial, [string]$ExpectedAvd, [bool]$Wear)
    $device = (& $AdbPath devices) | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+device$" } | Select-Object -First 1
    if (-not $device) { throw "Explicit target '$Serial' is not connected and ready." }
    $qemu = ((Invoke-Adb $Serial @('shell', 'getprop', 'ro.kernel.qemu')).Output -join '').Trim()
    $boot = ((Invoke-Adb $Serial @('shell', 'getprop', 'sys.boot_completed')).Output -join '').Trim()
    $avd = ((Invoke-Adb $Serial @('shell', 'getprop', 'ro.boot.qemu.avd_name')).Output -join '').Trim()
    $characteristics = ((Invoke-Adb $Serial @('shell', 'getprop', 'ro.build.characteristics')).Output -join '').Trim()
    if ($qemu -ne '1' -or $boot -ne '1' -or $avd -ne $ExpectedAvd) {
        throw "Refusing nonmatching target $Serial (qemu=$qemu boot=$boot avd=$avd; expected $ExpectedAvd)."
    }
    if (($characteristics -match 'watch') -ne $Wear) { throw "Refusing wrong device kind at $Serial ($characteristics)." }
    $endpoint = (Invoke-Adb $Serial @('shell', 'am', 'broadcast', '-a', 'com.google.android.gms.wearable.EMULATOR', '--es', 'operation', 'get-pairing-status')).Output -join "`n"
    if ($endpoint -notmatch 'result=1' -or ($Wear -and $endpoint -notmatch 'Peer:\[[^\]]+,true,true\]')) {
        throw "Wear emulator pairing not proven for $Serial`: $endpoint"
    }
}

function Assert-Ungated {
    param([string]$Serial, [string]$Name)
    # Refuse to time a paused production gate. This never deletes another run's gate state.
    try {
        $listing = (Invoke-Adb $Serial @('shell', 'run-as', $AppPackage, 'ls', 'files/sync_ui_gate')).Output -join "`n"
        if ($listing -match '(?m)^active\.json\s*$') {
            throw "Active sync UI gate present on $Name ($Serial). Ungated timing is invalid; disarm/release the gated harness first."
        }
    } catch {
        $message = $_.Exception.Message
        if ($message -match 'No such file or directory|not found|does not exist') { return }
        if ($message -match 'Active sync UI gate present') { throw }
        throw "Could not inspect run-scoped gate state on $Name ($Serial); refusing ungated timing. $message"
    }
}

function Assert-Installed {
    param([string]$Serial, [string]$Name)
    $appPath = ((Invoke-Adb $Serial @('shell', 'pm', 'path', $AppPackage)).Output -join "`n")
    if ($appPath -notmatch '(?m)^package:') { throw "$Name ($Serial) does not have $AppPackage installed; this runner never builds or installs." }
    $instrumentation = ((Invoke-Adb $Serial @('shell', 'pm', 'list', 'instrumentation')).Output -join "`n")
    $runner = "$AppPackage.test/androidx.test.runner.AndroidJUnitRunner"
    if ($instrumentation -notmatch [regex]::Escape($runner)) {
        throw "$Name ($Serial) does not have the androidTest runner installed ($runner); this runner never builds or installs."
    }
    $dump = ((Invoke-Adb $Serial @('shell', 'dumpsys', 'package', $AppPackage)).Output -join "`n")
    $versionName = if ($dump -match '(?m)^\s*versionName=(\S+)') { $Matches[1] } else { 'unknown' }
    $versionCode = if ($dump -match '(?m)^\s*versionCode=(\d+)') { $Matches[1] } else { 'unknown' }
    $lastUpdate = if ($dump -match '(?m)^\s*lastUpdateTime=([^\r\n]+)') { $Matches[1].Trim() } else { 'unknown' }
    return [pscustomobject]@{ Serial = $Serial; Name = $Name; VersionName = $versionName; VersionCode = $versionCode; LastUpdateTime = $lastUpdate }
}

function Invoke-Instrumentation {
    param(
        [string]$Serial,
        [string]$Class,
        [string]$Method,
        [string]$Label,
        [hashtable]$ExtraArguments = @{}
    )
    $selector = "$Class#$Method"
    $runner = "$AppPackage.test/androidx.test.runner.AndroidJUnitRunner"
    $instrumentArgs = @('shell', 'am', 'instrument', '-w', '-r', '-e', 'class', $selector, '-e', 'run_id', $RunId)
    foreach ($key in $ExtraArguments.Keys) {
        $instrumentArgs += @('-e', [string]$key, [string]$ExtraArguments[$key])
    }
    $instrumentArgs += $runner
    $instrumentation = Invoke-Adb $Serial $instrumentArgs
    $output = $instrumentation.Output
    $code = $instrumentation.ExitCode
    $stamp = Get-UtcNowIso
    @("timestamp_utc=$stamp", "serial=$Serial", "selector=$selector", "run_id=$RunId", "exit=$code", '') + $output |
        Set-Content -LiteralPath (Join-Path $evidence "$Label.instrumentation.log") -Encoding utf8
    $text = $output -join "`n"
    if ($code -ne 0 -or $text -notmatch '(?m)^\s*OK \([1-9]\d* tests?\)' -or
        $text -match 'FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed') {
        throw "$Label instrumentation failed. See $evidence."
    }
    return $text
}

function Get-UiHierarchy {
    param([string]$Serial, [int]$Attempts = 4)
    $remote = '/sdcard/window.xml'
    $lastDump = ''
    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        Invoke-Adb $Serial @('shell', 'rm', '-f', $remote) | Out-Null
        try { $lastDump = ((Invoke-Adb $Serial @('shell', 'uiautomator', 'dump', $remote)).Output -join "`n") } catch { $lastDump = $_.Exception.Message }
        try { $xml = ((Invoke-Adb $Serial @('shell', 'cat', $remote)).Output -join "`n") } catch { $xml = '' }
        if ($xml -match '<hierarchy') { return $xml }
        Start-Sleep -Milliseconds 300
    }
    throw "uiautomator never produced a fresh hierarchy on ${Serial}: $lastDump"
}

function Wait-ForUiNode {
    param([string]$Serial, [string]$Pattern, [int]$TimeoutSeconds = 30, [string]$Description)
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastError = $null
    do {
        try {
            $xml = Get-UiHierarchy $Serial
            $match = [regex]::Match($xml, $Pattern)
            if ($match.Success) { return [pscustomobject]@{ Xml = $xml; Match = $match } }
        } catch { $lastError = $_.Exception.Message }
        Start-Sleep -Milliseconds 500
    } while ([DateTimeOffset]::UtcNow -lt $deadline)
    throw "$Description did not become visible within $TimeoutSeconds seconds. $lastError"
}

function Get-VisibleTextFromXml {
    param([string]$Xml)
    return @([regex]::Matches($Xml, '(?:text|content-desc)="([^"]*)"') | ForEach-Object {
        [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value)
    })
}

function Get-SyncPhasesFromText {
    param([string[]]$Texts)
    $joined = $Texts -join ' '
    $phases = [System.Collections.Generic.List[string]]::new()
    $connectingWithProfile = $joined -match '(?i)Connecting\s*·'
    $connectingWithCancel = ($joined -match '(?i)Connecting') -and ($joined -match '(?i)Cancel')
    if ($connectingWithProfile -or $connectingWithCancel) { $phases.Add('CONNECTING') }
    if ($joined -match '(?i)Transferring data') { $phases.Add('TRANSFERRING') }
    if ($joined -match '(?i)Processing data') { $phases.Add('PROCESSING') }
    if ($joined -match '(?i)Sync complete') { $phases.Add('COMPLETED') }
    return @($phases)
}

function Get-ProfileLabelsFromText {
    param([string[]]$Texts, [string]$EffectiveRunId)
    $joined = $Texts -join ' '
    $pattern = 'E2E-' + [regex]::Escape($EffectiveRunId) + '-\d+'
    return @([regex]::Matches($joined, $pattern) | ForEach-Object { $_.Value } | Sort-Object -Unique)
}

function Invoke-SamplerLoop {
    $remote = '/sdcard/ungated_sync_observation.xml'
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($SamplerTimeoutSeconds)
    $sequence = 0
    $errors = 0
    $lastSignature = $null
    $frequency = [Diagnostics.Stopwatch]::Frequency
    Add-JsonLine -Path $SamplerOutputPath -Record @{
        kind = 'sampler_start'; device = $SamplerDevice; serial = $SamplerSerial
        start_ticks = (Get-MonotonicTicks); frequency = $frequency
        start_utc = (Get-UtcNowIso); process_id = $PID
    }
    while ([DateTimeOffset]::UtcNow -lt $deadline -and -not (Test-Path -LiteralPath $SamplerStopPath)) {
        $startTicks = Get-MonotonicTicks
        $startUtc = Get-UtcNowIso
        $xml = ''
        $failure = $null
        try {
            $shellCommand = "rm -f $remote; uiautomator dump $remote >/dev/null 2>&1; cat $remote 2>/dev/null"
            $raw = & $SamplerAdbPath -s $SamplerSerial exec-out sh -c $shellCommand 2>&1
            $xml = ($raw | Out-String)
        } catch { $failure = $_.Exception.Message }
        $endTicks = Get-MonotonicTicks
        $endUtc = Get-UtcNowIso
        $ok = ($xml -match '<hierarchy')
        $texts = @()
        $phases = @()
        $profiles = @()
        if ($ok) {
            $texts = Get-VisibleTextFromXml $xml
            $phases = Get-SyncPhasesFromText $texts
            $profiles = Get-ProfileLabelsFromText $texts $SamplerRunId
        }
        $signature = (($phases -join '+') + '|' + ($profiles -join '+'))
        $xmlPath = $null
        if ($ok -and $signature -ne $lastSignature) {
            $phaseTag = if ($phases.Count -gt 0) { $phases -join '+' } else { 'unknown' }
            $profileTag = if ($profiles.Count -gt 0) { $profiles -join '+' } else { 'noprofile' }
            $safeProfile = ($profileTag -replace '[^A-Za-z0-9._-]', '_')
            $xmlPath = Join-Path $SamplerEvidenceDir ('{0:D5}-{1}-{2}.xml' -f $sequence, $phaseTag, $safeProfile)
            try { [IO.File]::WriteAllText($xmlPath, $xml, [Text.UTF8Encoding]::new($false)) } catch { $xmlPath = $null }
            $lastSignature = $signature
        }
        if (-not $ok) { $errors++ }
        $joinedText = ($texts -join '|')
        if ($joinedText.Length -gt 4000) { $joinedText = $joinedText.Substring(0, 4000) }
        Add-JsonLine -Path $SamplerOutputPath -Record @{
            kind = 'sample'; device = $SamplerDevice; serial = $SamplerSerial; sequence = $sequence
            start_ticks = $startTicks; end_ticks = $endTicks; frequency = $frequency
            start_utc = $startUtc; end_utc = $endUtc
            window_ms = [math]::Round(([double]($endTicks - $startTicks)) * 1000.0 / $frequency, 3)
            dump_ok = $ok; failure = $failure
            phases = $phases; profiles = $profiles
            profile_ambiguous = ($profiles.Count -gt 1)
            visible_text = $joinedText; xml_saved = $xmlPath
        }
        $sequence++
        Start-Sleep -Milliseconds $SamplerIntervalMilliseconds
    }
    Add-JsonLine -Path $SamplerOutputPath -Record @{
        kind = 'sampler_end'; device = $SamplerDevice; serial = $SamplerSerial
        end_ticks = (Get-MonotonicTicks); frequency = $frequency; end_utc = (Get-UtcNowIso)
        samples = $sequence; dump_failures = $errors
    }
}

function Start-LogStream {
    param([string]$Serial, [string]$OutPath, [string]$ErrPath)
    $arguments = @(
        '-s', $Serial, 'logcat', '-v', 'epoch',
        '-s', 'SyncUiPhase:D', 'DataLayerSync:D', 'PhoneToWatchSyncCoordinator:D', 'MultiProfileSyncE2E:I', '*:S'
    )
    return Start-Process -FilePath $AdbPath -ArgumentList $arguments -RedirectStandardOutput $OutPath `
        -RedirectStandardError $ErrPath -PassThru @hiddenWindow
}

function Stop-OwnedProcess {
    param($Process, [int]$TimeoutSeconds = 10)
    if ($null -eq $Process) { return }
    try {
        if (-not $Process.HasExited) { Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue }
    } catch { }
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        try { if ($Process.HasExited) { break } } catch { break }
        Start-Sleep -Milliseconds 100
    }
}

function Get-DeviceClockSample {
    param([string]$Serial, [string]$DeviceName, [string]$ClockPath)
    $hostBefore = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $rawLines = @((Invoke-Adb $Serial @('shell', 'date', '+%s%N')).Output | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ -match '^\d+$' })
    $raw = if ($rawLines.Count -gt 0) { $rawLines[-1] } else { '' }
    $hostAfter = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    $precision = 1.0
    if ($raw -match '^\d{19}$') {
        $deviceMs = [double]::Parse($raw, [Globalization.CultureInfo]::InvariantCulture) / 1000000.0
    } else {
        $rawSecondLines = @((Invoke-Adb $Serial @('shell', 'date', '+%s')).Output | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ -match '^\d{10}$' })
        $rawSeconds = if ($rawSecondLines.Count -gt 0) { $rawSecondLines[-1] } else { '' }
        if ($rawSeconds -notmatch '^\d{10}$') { throw "Could not read a usable device clock from $DeviceName ($Serial): '$raw' / '$rawSeconds'." }
        $deviceMs = [double]::Parse($rawSeconds, [Globalization.CultureInfo]::InvariantCulture) * 1000.0
        $precision = 1000.0
    }
    $hostMid = ($hostBefore + $hostAfter) / 2.0
    $rtt = [double]($hostAfter - $hostBefore)
    Add-JsonLine -Path $ClockPath -Record @{
        kind = 'sample'; device = $DeviceName; serial = $Serial
        host_utc_ms = $hostMid; device_epoch_ms = $deviceMs; rtt_ms = $rtt; precision_ms = $precision
        offset_ms = $deviceMs - $hostMid
    }
    return [pscustomobject]@{ DeviceEpochMs = $deviceMs; HostUtcMs = $hostMid; OffsetMs = $deviceMs - $hostMid; RttMs = $rtt; PrecisionMs = $precision }
}
function Export-ObservationArtifacts {
    param([string]$EvidenceDir, [string]$EffectiveRunId)
    $clockPath = Join-Path $EvidenceDir 'clock-alignment.jsonl'
    $clockRecords = @(Read-JsonLines $clockPath)
    $streamStart = @{}
    foreach ($device in @('phone', 'watch')) {
        $starts = @($clockRecords | Where-Object { $_.kind -eq 'stream_start' -and $_.device -eq $device })
        if ($starts.Count -gt 0) { $streamStart[$device] = [double]$starts[-1].device_epoch_ms }
    }
    $publicationPath = Join-Path $EvidenceDir 'publication-events.jsonl'
    $lifecyclePath = Join-Path $EvidenceDir 'sync-lifecycle-events.jsonl'
    Set-Content -LiteralPath $publicationPath -Value '' -Encoding utf8
    Set-Content -LiteralPath $lifecyclePath -Value '' -Encoding utf8
    $linePattern = '^\s*(?<ts>\d+(?:\.\d+)?)\s+\d+\s+\d+\s+[VDIWEF]\s+(?<tag>[^:]+):\s*(?<msg>.*)$'
    foreach ($device in @('phone', 'watch')) {
        $logPath = Join-Path $EvidenceDir "$device-sync.log"
        if (-not (Test-Path -LiteralPath $logPath)) { continue }
        $startMs = if ($streamStart.ContainsKey($device)) { $streamStart[$device] - 1000.0 } else { 0.0 }
        foreach ($line in ([IO.File]::ReadAllLines($logPath))) {
            $match = [regex]::Match($line, $linePattern)
            if (-not $match.Success) { continue }
            $tsMs = [double]::Parse($match.Groups['ts'].Value, [Globalization.CultureInfo]::InvariantCulture) * 1000.0
            if ($tsMs -lt $startMs) { continue }
            $tag = $match.Groups['tag'].Value.Trim()
            $message = $match.Groups['msg'].Value
            if ($tag -eq 'SyncUiPhase') {
                $phaseMatch = [regex]::Match($message, 'displayed (?<shown>[A-Z_]+) \(requested (?<req>[A-Z_]+)\) profile=(?<profile>\S+)')
                if ($phaseMatch.Success) {
                    $profile = $phaseMatch.Groups['profile'].Value
                    if ($profile -eq '-') { $profile = $null }
                    Add-JsonLine -Path $publicationPath -Record @{
                        kind = 'ui_publication'; source = 'SyncUiPhase'; device = $device
                        device_epoch_ms = $tsMs; shown_phase = $phaseMatch.Groups['shown'].Value
                        requested_phase = $phaseMatch.Groups['req'].Value; profile = $profile; raw = $message
                    }
                }
                continue
            }
            if ($tag -ne 'DataLayerSync') { continue }
            $lifecycleMatches = @(
                @{ event = 'start'; pattern = 'Starting app backup, transactionId=(\S+)' },
                @{ event = 'request'; pattern = 'Sending sync request for transaction: (\S+)' },
                @{ event = 'request'; pattern = 'Received SYNC_REQUEST for transaction: (\S+)' },
                @{ event = 'profile_binding'; pattern = 'Applying backup tx=(\S+) to profile=(\S+)' },
                @{ event = 'complete'; pattern = 'Sync completed successfully for (?:backup )?transaction: (\S+)' }
            )
            foreach ($item in $lifecycleMatches) {
                $rx = [regex]::Match($message, $item.pattern)
                if (-not $rx.Success) { continue }
                if ($item.event -eq 'profile_binding') {
                    Add-JsonLine -Path $lifecyclePath -Record @{
                        kind = 'lifecycle'; event = 'profile_binding'; device = $device
                        device_epoch_ms = $tsMs; transaction_id = $rx.Groups[1].Value
                        profile_id = $rx.Groups[2].Value; raw = $message
                    }
                } else {
                    Add-JsonLine -Path $lifecyclePath -Record @{
                        kind = 'lifecycle'; event = $item.event; device = $device
                        device_epoch_ms = $tsMs; transaction_id = $rx.Groups[1].Value; raw = $message
                    }
                }
                break
            }
        }
    }
    return [pscustomobject]@{ PublicationPath = $publicationPath; LifecyclePath = $lifecyclePath }
}

function Get-MedianValue {
    param([double[]]$Values)
    if ($null -eq $Values -or $Values.Count -eq 0) { return $null }
    $sorted = @($Values | Sort-Object)
    $mid = [int][math]::Floor($sorted.Count / 2)
    if ($sorted.Count % 2 -eq 0) { return ($sorted[$mid - 1] + $sorted[$mid]) / 2.0 }
    return $sorted[$mid]
}

function Get-ClockAlignment {
    param([string]$EvidenceDir)
    $records = @(Read-JsonLines (Join-Path $EvidenceDir 'clock-alignment.jsonl'))
    $result = @{}
    foreach ($device in @('phone', 'watch')) {
        $samples = @($records | Where-Object { $_.kind -eq 'sample' -and $_.device -eq $device })
        if ($samples.Count -eq 0) {
            $result[$device] = @{ available = $false; offset_ms = 0.0; uncertainty_ms = $null; sample_count = 0 }
            continue
        }
        $offsets = @($samples | ForEach-Object { [double]$_.offset_ms })
        $min = ($offsets | Measure-Object -Minimum).Minimum
        $max = ($offsets | Measure-Object -Maximum).Maximum
        $maxRtt = ($samples | ForEach-Object { [double]$_.rtt_ms } | Measure-Object -Maximum).Maximum
        $maxPrecision = ($samples | ForEach-Object { [double]$_.precision_ms } | Measure-Object -Maximum).Maximum
        $mid = ($min + $max) / 2.0
        $uncertainty = (($max - $min) / 2.0) + ($maxRtt / 2.0) + ($maxPrecision / 2.0) + 0.5
        $result[$device] = @{
            available = $true; offset_ms = $mid; uncertainty_ms = $uncertainty; sample_count = $samples.Count
            offset_min_ms = $min; offset_max_ms = $max
        }
    }
    return $result
}

function Get-SamplingStats {
    param($Samples, [long]$BaseTicks, [double]$Frequency)
    $okSamples = @($Samples | Where-Object { $_.kind -eq 'sample' -and $_.dump_ok })
    $windows = @($okSamples | ForEach-Object { [double]$_.window_ms })
    $starts = @($okSamples | ForEach-Object { Convert-TicksToMilliseconds ([long]$_.start_ticks) $BaseTicks $Frequency })
    $gaps = @()
    for ($i = 1; $i -lt $starts.Count; $i++) { $gaps += ($starts[$i] - $starts[$i - 1]) }
    $phases = @($okSamples | ForEach-Object { @($_.phases) } | Where-Object { $_ } | Sort-Object -Unique)
    $profilesSeen = @($okSamples | ForEach-Object { @($_.profiles) } | Where-Object { $_ } | Sort-Object -Unique)
    return @{
        sample_count = @($Samples | Where-Object { $_.kind -eq 'sample' }).Count
        hierarchy_samples = $okSamples.Count
        dump_failure_count = @($Samples | Where-Object { $_.kind -eq 'sample' -and -not $_.dump_ok }).Count
        max_observation_window_ms = if ($windows.Count -gt 0) { [math]::Round(($windows | Measure-Object -Maximum).Maximum, 3) } else { $null }
        median_observation_window_ms = if ($windows.Count -gt 0) { [math]::Round((Get-MedianValue $windows), 3) } else { $null }
        max_sample_gap_ms = if ($gaps.Count -gt 0) { [math]::Round(($gaps | Measure-Object -Maximum).Maximum, 3) } else { $null }
        phases_observed = $phases
        profiles_observed = $profilesSeen
    }
}

function Get-ObservationWindows {
    param($Samples, [long]$BaseTicks, [double]$Frequency)
    $map = @{}
    foreach ($sample in @($Samples | Where-Object { $_.kind -eq 'sample' -and $_.dump_ok })) {
        $profiles = @($sample.profiles)
        $profile = if ($profiles.Count -eq 1) { $profiles[0] } elseif ($profiles.Count -eq 0) { '<no-profile>' } else { '<ambiguous-profile>' }
        $startMs = Convert-TicksToMilliseconds ([long]$sample.start_ticks) $BaseTicks $Frequency
        $endMs = Convert-TicksToMilliseconds ([long]$sample.end_ticks) $BaseTicks $Frequency
        foreach ($phase in @($sample.phases)) {
            $key = "$($sample.device)|$profile|$phase"
            if (-not $map.ContainsKey($key) -or $startMs -lt $map[$key].start_ms) {
                $map[$key] = @{
                    device = $sample.device; profile = $profile; phase = $phase
                    start_ms = [math]::Round($startMs, 3); end_ms = [math]::Round($endMs, 3)
                    window_ms = [math]::Round($endMs - $startMs, 3); sequence = $sample.sequence
                }
            }
        }
    }
    return $map
}

function Get-PublicationEvents {
    param($Events, $Clock, $Transactions)
    $map = @{}
    foreach ($event in @($Events | Where-Object { $_.kind -eq 'ui_publication' })) {
        $profile = if ([string]::IsNullOrWhiteSpace([string]$event.profile)) { '<no-profile>' } else { [string]$event.profile }
        $key = "$($event.device)|$profile|$($event.shown_phase)"
        $alignment = $Clock[$event.device]
        $hostMs = if ($alignment.available) { [double]$event.device_epoch_ms - [double]$alignment.offset_ms } else { $null }
        $uncertainty = if ($alignment.available) { [double]$alignment.uncertainty_ms } else { $null }
        $transactionId = $null
        $transactionAssociation = 'unavailable'
        if ($null -ne $Transactions -and $profile -notlike '<*>' -and $null -ne $hostMs) {
            $bound = @($Transactions.TransactionBindings.Keys | Where-Object { $Transactions.TransactionBindings[$_] -eq $profile })
            $tolerance = if ($null -ne $uncertainty) { [double]$uncertainty + 1.0 } else { 1.0 }
            $overlapping = @($bound | Where-Object {
                $candidate = $_
                $tx = @($Transactions.Windows[$event.device] | Where-Object { $_.transaction_id -eq $candidate }) | Select-Object -First 1
                if ($null -eq $tx) { return $false }
                $start = if ($null -ne $tx.start_ms) { [double]$tx.start_ms } else { [double]::NegativeInfinity }
                $end = if ($null -ne $tx.end_ms) { [double]$tx.end_ms } else { [double]::PositiveInfinity }
                $start -le ($hostMs + $tolerance) -and $end -ge ($hostMs - $tolerance)
            })
            $candidates = if ($overlapping.Count -gt 0) { $overlapping } else { $bound }
            $candidates = @($candidates | Where-Object { $_ } | Sort-Object -Unique)
            if ($candidates.Count -eq 1) { $transactionId = $candidates[0]; $transactionAssociation = 'unique-overlap-or-binding' }
            elseif ($candidates.Count -gt 1) { $transactionAssociation = 'ambiguous' }
        }
        if (-not $map.ContainsKey($key) -or ($null -ne $hostMs -and $hostMs -lt $map[$key].host_ms)) {
            $map[$key] = @{
                device = $event.device; profile = $profile; phase = [string]$event.shown_phase
                requested_phase = [string]$event.requested_phase
                host_ms = $hostMs; uncertainty_ms = $uncertainty
                device_epoch_ms = [double]$event.device_epoch_ms
                transaction_id = $transactionId
                transaction_association = $transactionAssociation
            }
        }
    }
    return $map
}

function Get-RunProfileId {
    param([string]$EffectiveRunId, [int]$Index)
    $md5 = [Security.Cryptography.MD5]::Create()
    try { $bytes = $md5.ComputeHash([Text.Encoding]::UTF8.GetBytes("paired-sync:${EffectiveRunId}:$Index")) } finally { $md5.Dispose() }
    $bytes[6] = [byte](($bytes[6] -band 0x0F) -bor 0x30)
    $bytes[8] = [byte](($bytes[8] -band 0x3F) -bor 0x80)
    $hex = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    return "$($hex.Substring(0,8))-$($hex.Substring(8,4))-$($hex.Substring(12,4))-$($hex.Substring(16,4))-$($hex.Substring(20,12))"
}

function Get-TransactionWindows {
    param($LifecycleEvents, $Clock, [string]$EffectiveRunId)
    $profileIdToName = @{}
    for ($index = 0; $index -le 1; $index++) {
        $profileIdToName[(Get-RunProfileId $EffectiveRunId $index)] = "E2E-$EffectiveRunId-$($index + 1)"
    }
    $windows = @{}
    # transactionId -> profile display name, built from the only production log line that
    # carries both identities: "Applying backup tx=... to profile=<profileId>".
    $transactionBindings = @{}
    foreach ($device in @('phone', 'watch')) {
        $deviceEvents = @($LifecycleEvents | Where-Object { $_.kind -eq 'lifecycle' -and $_.device -eq $device })
        $byTransaction = @{}
        foreach ($event in $deviceEvents) {
            if ($event.event -eq 'profile_binding') {
                $profileId = [string]$event.profile_id
                $transactionId = [string]$event.transaction_id
                $name = if ($profileIdToName.ContainsKey($profileId)) { $profileIdToName[$profileId] } else { "<external:$profileId>" }
                if (-not [string]::IsNullOrWhiteSpace($transactionId)) { $transactionBindings[$transactionId] = $name }
                continue
            }
            $transactionId = [string]$event.transaction_id
            if (-not $byTransaction.ContainsKey($transactionId)) {
                $byTransaction[$transactionId] = @{ transaction_id = $transactionId; start_ms = $null; end_ms = $null }
            }
            $alignment = $Clock[$device]
            if (-not $alignment.available) { continue }
            $hostMs = [double]$event.device_epoch_ms - [double]$alignment.offset_ms
            if ($event.event -eq 'start' -or $event.event -eq 'request') {
                if ($null -eq $byTransaction[$transactionId].start_ms -or $hostMs -lt $byTransaction[$transactionId].start_ms) {
                    $byTransaction[$transactionId].start_ms = $hostMs
                }
            } elseif ($event.event -eq 'complete') {
                if ($null -eq $byTransaction[$transactionId].end_ms -or $hostMs -gt $byTransaction[$transactionId].end_ms) {
                    $byTransaction[$transactionId].end_ms = $hostMs
                }
            }
        }
        $windows[$device] = @($byTransaction.Values)
    }
    return @{ Windows = $windows; ProfileIdToName = $profileIdToName; TransactionBindings = $transactionBindings }
}

function Resolve-TransactionForObservation {
    param($Device, [string]$ProfileName, [double]$StartMs, [double]$EndMs, $Transactions, $Clock)
    $alignment = $Clock[$Device]
    $tolerance = if ($alignment.available) { [double]$alignment.uncertainty_ms + 1.0 } else { 1.0 }
    $candidates = @()
    if ($Device -eq 'watch') {
        $bound = @($Transactions.TransactionBindings.Keys | Where-Object { $Transactions.TransactionBindings[$_] -eq $ProfileName })
        # The binding proves ownership but a profile can have more than one transaction (retry).
        # Prefer the bound transactions whose lifecycle overlaps this observation window.
        $overlapping = @($bound | Where-Object {
            $transactionId = $_
            $tx = @($Transactions.Windows[$Device] | Where-Object { $_.transaction_id -eq $transactionId }) | Select-Object -First 1
            if ($null -eq $tx) { return $false }
            $start = if ($null -ne $tx.start_ms) { [double]$tx.start_ms } else { [double]::NegativeInfinity }
            $end = if ($null -ne $tx.end_ms) { [double]$tx.end_ms } else { [double]::PositiveInfinity }
            $start -le ($EndMs + $tolerance) -and $end -ge ($StartMs - $tolerance)
        })
        $candidates = if ($overlapping.Count -gt 0) { $overlapping } else { $bound }
    } else {
        $candidates = @(
            @($Transactions.Windows[$Device]) | Where-Object {
                $tx = $_
                $start = if ($null -ne $tx.start_ms) { [double]$tx.start_ms } else { [double]::NegativeInfinity }
                $end = if ($null -ne $tx.end_ms) { [double]$tx.end_ms } else { [double]::PositiveInfinity }
                $start -le ($EndMs + $tolerance) -and $end -ge ($StartMs - $tolerance)
            } | ForEach-Object { $_.transaction_id }
        )
    }
    $candidates = @($candidates | Where-Object { $_ } | Sort-Object -Unique)
    if ($candidates.Count -eq 1) { return @{ transaction_id = $candidates[0]; association = 'unique-overlap-or-binding' } }
    if ($candidates.Count -gt 1) { return @{ transaction_id = $null; association = 'ambiguous'; candidates = $candidates } }
    return @{ transaction_id = $null; association = 'unavailable'; candidates = @() }
}

function Invoke-Analysis {
    param([string]$EvidenceDir)
    $timeline = Get-Content -Raw -LiteralPath (Join-Path $EvidenceDir 'timeline.json') | ConvertFrom-Json
    $baseTicks = [long]$timeline.start_ticks
    $frequency = [double]$timeline.frequency
    $phoneSamples = @(Read-JsonLines (Join-Path $EvidenceDir 'samples-phone.jsonl'))
    $watchSamples = @(Read-JsonLines (Join-Path $EvidenceDir 'samples-watch.jsonl'))
    $publicationEvents = @(Read-JsonLines (Join-Path $EvidenceDir 'publication-events.jsonl'))
    $lifecycleEvents = @(Read-JsonLines (Join-Path $EvidenceDir 'sync-lifecycle-events.jsonl'))
    $clock = Get-ClockAlignment $EvidenceDir
    $observations = @{}
    foreach ($pair in @(@{ Device = 'phone'; Samples = $phoneSamples }, @{ Device = 'watch'; Samples = $watchSamples })) {
        $windows = Get-ObservationWindows $pair.Samples $baseTicks $frequency
        foreach ($key in $windows.Keys) { $observations[$key] = $windows[$key] }
    }
    $transactions = Get-TransactionWindows $lifecycleEvents $clock $timeline.run_id
    $publications = Get-PublicationEvents $publicationEvents $clock $transactions
    $profiles = @(
        @($observations.Values | ForEach-Object { $_.profile }) +
        @($publications.Values | ForEach-Object { $_.profile }) |
            Where-Object { $_ -and $_ -notlike '<*>' } | Sort-Object -Unique
    )
    $phases = @('CONNECTING', 'TRANSFERRING', 'PROCESSING', 'COMPLETED')
    $comparisons = [System.Collections.Generic.List[object]]::new()
    foreach ($profile in $profiles) {
        foreach ($phase in $phases) {
            $phoneObs = $observations["phone|$profile|$phase"]
            $watchObs = $observations["watch|$profile|$phase"]
            $phonePub = $publications["phone|$profile|$phase"]
            $watchPub = $publications["watch|$profile|$phase"]
            if ($null -eq $phoneObs -and $null -eq $watchObs -and $null -eq $phonePub -and $null -eq $watchPub) { continue }
            $classification = 'insufficient_evidence'
            $claim = 'No observation or publication evidence for this profile/phase pair.'
            $gapLowerBound = $null
            if ($null -ne $phoneObs -and $null -ne $watchObs) {
                $overlap = -not ($phoneObs.end_ms -lt $watchObs.start_ms -or $watchObs.end_ms -lt $phoneObs.start_ms)
                if ($overlap) {
                    $classification = 'indistinguishable_at_sampling_resolution'
                    $claim = 'First-seen hierarchy windows overlap; ordering and exact simultaneity cannot be resolved at this sampling rate.'
                } elseif ($phoneObs.end_ms -lt $watchObs.start_ms) {
                    $classification = 'phone_first_observed'
                    $gapLowerBound = [math]::Round($watchObs.start_ms - $phoneObs.end_ms, 3)
                    $claim = "Phone phase was already visible before the first Watch observation window began; observed order is phone-first with a lower-bound gap of $gapLowerBound ms. This is not a publication-time proof."
                } else {
                    $classification = 'watch_first_observed'
                    $gapLowerBound = [math]::Round($phoneObs.start_ms - $watchObs.end_ms, 3)
                    $claim = "Watch phase was already visible before the first Phone observation window began; observed order is watch-first with a lower-bound gap of $gapLowerBound ms. This is not a publication-time proof."
                }
            } elseif ($null -ne $phoneObs -or $null -ne $watchObs) {
                $observedDevice = if ($null -ne $phoneObs) { 'phone' } else { 'watch' }
                $otherHasPublication = if ($observedDevice -eq 'phone') { $null -ne $watchPub } else { $null -ne $phonePub }
                if ($otherHasPublication) {
                    $classification = 'publication_but_other_device_unobserved'
                    $claim = "Only $observedDevice produced a hierarchy observation and only the other device produced a UI-publication log; no hierarchy window exists on both devices, so cross-device timing is not comparable."
                } else {
                    $classification = 'single_device_observation_only'
                    $claim = "Only $observedDevice produced a hierarchy observation for this profile/phase; cross-device timing is not comparable."
                }
            } elseif ($null -ne $watchPub) {
                $classification = 'publication_but_other_device_unobserved'
                $claim = 'Only the Watch UI-publication log exists; no hierarchy window exists on both devices, so cross-device timing is not comparable.'
            }
            $watchPublicationToObservation = $null
            if ($null -ne $watchPub -and $null -ne $watchObs -and $null -ne $watchPub.host_ms) {
                $watchPublicationToObservation = [math]::Round($watchObs.start_ms - [double]$watchPub.host_ms, 3)
            }
            $watchPublicationOrderVsPhoneWindow = $null
            $watchPublicationInsidePhoneWindow = $null
            if ($null -ne $watchPub -and $null -ne $phoneObs -and $null -ne $watchPub.host_ms) {
                $publicationTolerance = if ($null -ne $watchPub.uncertainty_ms) { [double]$watchPub.uncertainty_ms } else { 0.0 }
                $watchPublicationInsidePhoneWindow = ($watchPub.host_ms -ge ($phoneObs.start_ms - $publicationTolerance)) -and
                    ($watchPub.host_ms -le ($phoneObs.end_ms + $publicationTolerance))
                if ($watchPub.host_ms -lt ($phoneObs.start_ms - $publicationTolerance)) {
                    $watchPublicationOrderVsPhoneWindow = 'watch_published_before_phone_observation_window'
                } elseif ($watchPub.host_ms -gt ($phoneObs.end_ms + $publicationTolerance)) {
                    $watchPublicationOrderVsPhoneWindow = 'watch_published_after_phone_observation_window'
                } else {
                    $watchPublicationOrderVsPhoneWindow = 'watch_publication_inside_phone_observation_window'
                }
            }
            $phoneTransaction = if ($null -ne $phoneObs) {
                Resolve-TransactionForObservation 'phone' $profile $phoneObs.start_ms $phoneObs.end_ms $transactions $clock
            } else { @{ transaction_id = $null; association = 'unavailable' } }
            $watchTransaction = if ($null -ne $watchObs) {
                Resolve-TransactionForObservation 'watch' $profile $watchObs.start_ms $watchObs.end_ms $transactions $clock
            } else { @{ transaction_id = $null; association = 'unavailable' } }
            $fixturePrefix = "E2E-$($timeline.run_id)-"
            $profileId = $null
            if ($profile.StartsWith($fixturePrefix, [StringComparison]::Ordinal)) {
                $suffix = $profile.Substring($fixturePrefix.Length)
                if ($suffix -match '^[12]$') { $profileId = Get-RunProfileId $timeline.run_id ([int]$suffix - 1) }
            }
            $comparisons.Add([pscustomobject]@{
                profile = $profile
                profile_id = $profileId
                phase = $phase
                phone_observation = $phoneObs
                watch_observation = $watchObs
                phone_publication = $phonePub
                watch_publication = $watchPub
                watch_publication_to_first_observation_ms = $watchPublicationToObservation
                watch_publication_inside_phone_observation_window = $watchPublicationInsidePhoneWindow
                watch_publication_order_vs_phone_window = $watchPublicationOrderVsPhoneWindow
                observation_overlap = if ($null -ne $phoneObs -and $null -ne $watchObs) {
                    -not ($phoneObs.end_ms -lt $watchObs.start_ms -or $watchObs.end_ms -lt $phoneObs.start_ms)
                } else { $null }
                observed_order_gap_lower_bound_ms = $gapLowerBound
                classification = $classification
                claim = $claim
                phone_transaction = $phoneTransaction
                watch_transaction = $watchTransaction
            })
        }
    }
    $summary = [pscustomobject]@{
        total_rows = $comparisons.Count
        both_device_observations = @($comparisons | Where-Object { $null -ne $_.phone_observation -and $null -ne $_.watch_observation }).Count
        indistinguishable_at_sampling_resolution = @($comparisons | Where-Object { $_.classification -eq 'indistinguishable_at_sampling_resolution' }).Count
        phone_first_observed = @($comparisons | Where-Object { $_.classification -eq 'phone_first_observed' }).Count
        watch_first_observed = @($comparisons | Where-Object { $_.classification -eq 'watch_first_observed' }).Count
        single_device_observation_only = @($comparisons | Where-Object { $_.classification -eq 'single_device_observation_only' }).Count
        publication_but_other_device_unobserved = @($comparisons | Where-Object { $_.classification -eq 'publication_but_other_device_unobserved' }).Count
        insufficient_evidence = @($comparisons | Where-Object { $_.classification -eq 'insufficient_evidence' }).Count
    }
    $report = [pscustomobject]@{
        run_id = $timeline.run_id
        generated_utc = Get-UtcNowIso
        evidence_dir = $EvidenceDir
        comparison_basis = 'parallel per-device uiautomator hierarchy observations with host monotonic start/end windows; Watch SyncUiPhase production log only; phone emits no matching UI-publication log'
        false_simultaneity_guard = $true
        sampling = [pscustomobject]@{
            phone = Get-SamplingStats $phoneSamples $baseTicks $frequency
            watch = Get-SamplingStats $watchSamples $baseTicks $frequency
            requested_interval_ms = $timeline.sample_interval_ms
        }
        clock_alignment = [pscustomobject]$clock
        publication_event_counts = [pscustomobject]@{
            phone = @($publicationEvents | Where-Object { $_.kind -eq 'ui_publication' -and $_.device -eq 'phone' }).Count
            watch = @($publicationEvents | Where-Object { $_.kind -eq 'ui_publication' -and $_.device -eq 'watch' }).Count
        }
        unattributed = [pscustomobject]@{
            phone_hierarchy_samples_without_exactly_one_profile = @($phoneSamples | Where-Object { $_.kind -eq 'sample' -and $_.dump_ok -and @($_.profiles).Count -ne 1 }).Count
            watch_hierarchy_samples_without_exactly_one_profile = @($watchSamples | Where-Object { $_.kind -eq 'sample' -and $_.dump_ok -and @($_.profiles).Count -ne 1 }).Count
            ui_publications_without_profile = @($publicationEvents | Where-Object { $_.kind -eq 'ui_publication' -and [string]::IsNullOrWhiteSpace([string]$_.profile) }).Count
        }
        summary = $summary
        profiles = $profiles
        comparisons = $comparisons
        limitations = @(
            'Hierarchy observation windows are sampling intervals, not exact publication instants.',
            'Overlapping first-seen windows do not prove simultaneous publication; clock alignment uncertainty is also reported.',
            'A phase missing from hierarchy may still have been published (sampling miss); Watch publication logs are authoritative for Watch phase occurrence.',
            'The current phone UI path emits no SyncUiPhase publication log, so phone publication time is bounded only by hierarchy observation windows.',
            'Cross-device device-clock offsets are estimated by bracketing shell date calls and carry the reported uncertainty.',
            'No claim is made about same-frame rendering, screen refresh synchronization, or paused/gated behavior.'
        )
    }
    $json = $report | ConvertTo-Json -Depth 12
    Set-Content -LiteralPath (Join-Path $EvidenceDir 'timing-comparison.json') -Value $json -Encoding utf8
    $lines = [System.Collections.Generic.List[string]]::new()
    $lines.Add('MULTI-PROFILE UNGATED SYNC TIMING COMPARISON')
    $lines.Add("run_id=$($report.run_id)")
    $lines.Add("generated_utc=$($report.generated_utc)")
    $lines.Add('')
    $lines.Add('SAMPLING')
    foreach ($device in @('phone', 'watch')) {
        $stats = $report.sampling.$device
        $lines.Add("$device hierarchy_samples=$($stats.hierarchy_samples) max_window_ms=$($stats.max_observation_window_ms) median_window_ms=$($stats.median_observation_window_ms) max_gap_ms=$($stats.max_sample_gap_ms) phases=$($stats.phases_observed -join ',') profiles=$($stats.profiles_observed -join ',')")
    }
    $lines.Add('')
    $lines.Add("PUBLICATION LOGS phone=$($report.publication_event_counts.phone) watch=$($report.publication_event_counts.watch) unattributed_without_profile=$($report.unattributed.ui_publications_without_profile)")
    $lines.Add("SUMMARY rows=$($report.summary.total_rows) both_device_windows=$($report.summary.both_device_observations) indistinguishable=$($report.summary.indistinguishable_at_sampling_resolution) phone_first=$($report.summary.phone_first_observed) watch_first=$($report.summary.watch_first_observed) single_device=$($report.summary.single_device_observation_only) publication_only=$($report.summary.publication_but_other_device_unobserved)")
    $lines.Add('')
    $lines.Add('CLOCK ALIGNMENT')
    foreach ($device in @('phone', 'watch')) {
        $item = $report.clock_alignment.$device
        if ($item.available) {
            $lines.Add("$device offset_ms=$([math]::Round($item.offset_ms,3)) uncertainty_ms=$([math]::Round($item.uncertainty_ms,3)) samples=$($item.sample_count)")
        } else {
            $lines.Add("$device unavailable")
        }
    }
    $lines.Add('')
    $lines.Add('COMPARISONS (observed hierarchy windows relative to monotonic run start)')
    foreach ($row in $comparisons) {
        $phoneText = if ($null -ne $row.phone_observation) { "[$($row.phone_observation.start_ms),$($row.phone_observation.end_ms)]" } else { 'none' }
        $watchText = if ($null -ne $row.watch_observation) { "[$($row.watch_observation.start_ms),$($row.watch_observation.end_ms)]" } else { 'none' }
        $watchPubText = if ($null -ne $row.watch_publication -and $null -ne $row.watch_publication.host_ms) { "[$([math]::Round($row.watch_publication.host_ms,3))]" } else { 'none' }
        $lines.Add("profile=$($row.profile) phase=$($row.phase) phone_window_ms=$phoneText watch_window_ms=$watchText watch_publication_ms=$watchPubText classification=$($row.classification) gap_lb_ms=$($row.observed_order_gap_lower_bound_ms) watch_pub_vs_phone_window=$($row.watch_publication_order_vs_phone_window)")
        $lines.Add("  claim=$($row.claim)")
    }
    $lines.Add('')
    $lines.Add('LIMITATIONS')
    foreach ($limitation in $report.limitations) { $lines.Add("- $limitation") }
    Set-Content -LiteralPath (Join-Path $EvidenceDir 'timing-comparison.txt') -Value $lines -Encoding utf8
    return $report
}
function Save-DeviceScreenshot {
    param([string]$Serial, [string]$Path)
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = [Diagnostics.ProcessStartInfo]::new()
    $process.StartInfo.FileName = $AdbPath
    $process.StartInfo.Arguments = "-s $Serial exec-out screencap -p"
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    if (-not $process.Start()) { throw "Could not start adb screenshot for $Serial." }
    $file = [IO.File]::Create($Path)
    try { $process.StandardOutput.BaseStream.CopyTo($file) } finally { $file.Dispose() }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "Screenshot failed for $Serial`: $($process.StandardError.ReadToEnd())"
    }
    $bytes = [IO.File]::ReadAllBytes($Path)
    $pngSignature = [byte[]](137, 80, 78, 71, 13, 10, 26, 10)
    if ($bytes.Length -lt 24 -or -not [System.Linq.Enumerable]::SequenceEqual([byte[]]$bytes[0..7], $pngSignature) -or
        [System.Text.Encoding]::ASCII.GetString($bytes, 12, 4) -ne 'IHDR') {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "Screenshot is not a valid PNG for $Serial."
    }
}

function Start-SamplerProcess {
    param(
        [string]$Device,
        [string]$Serial,
        [string]$EvidenceDir,
        [string]$StopPath,
        [int]$TimeoutSeconds,
        [int]$IntervalMilliseconds,
        [string]$EffectiveRunId
    )
    $outputPath = Join-Path $EvidenceDir "samples-$Device.jsonl"
    $errorPath = Join-Path $EvidenceDir "sampler-$Device.err.log"
    $stdoutPath = Join-Path $EvidenceDir "sampler-$Device.out.log"
    $sampleDir = Join-Path $EvidenceDir "samples/$Device"
    New-Item -ItemType Directory -Path $sampleDir -Force | Out-Null
    $executable = (Get-Process -Id $PID).Path
    if ([string]::IsNullOrWhiteSpace($executable)) { $executable = Join-Path $PSHOME 'pwsh.exe' }
    $arguments = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
        '-SamplerWorker', '-SamplerDevice', $Device, '-SamplerSerial', $Serial,
        '-SamplerAdbPath', "`"$AdbPath`"", '-SamplerOutputPath', "`"$outputPath`"",
        '-SamplerStopPath', "`"$StopPath`"", '-SamplerEvidenceDir', "`"$sampleDir`"",
        '-SamplerTimeoutSeconds', [string]$TimeoutSeconds,
        '-SamplerIntervalMilliseconds', [string]$IntervalMilliseconds,
        '-SamplerRunId', $EffectiveRunId
    )
    $process = Start-Process -FilePath $executable -ArgumentList $arguments -RedirectStandardOutput $stdoutPath `
        -RedirectStandardError $errorPath -PassThru @hiddenWindow
    return [pscustomobject]@{ Process = $process; OutputPath = $outputPath; ErrorPath = $errorPath }
}

function Wait-ForSamplerReady {
    param($Sampler, [int]$TimeoutSeconds = 10)
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        $records = @(Read-JsonLines $Sampler.OutputPath)
        if (@($records | Where-Object { $_.kind -eq 'sampler_start' }).Count -gt 0) { return }
        if ($Sampler.Process.HasExited) { throw "Sampler process exited before publishing sampler_start: $(Get-Content -Raw -LiteralPath $Sampler.ErrorPath -ErrorAction SilentlyContinue)" }
        Start-Sleep -Milliseconds 50
    }
    throw "Sampler did not publish sampler_start within $TimeoutSeconds seconds: $($Sampler.OutputPath)"
}

function Get-LogCompletionCount {
    param([string]$Path, [double]$StartDeviceEpochMs)
    if (-not (Test-Path -LiteralPath $Path)) { return 0 }
    try { $text = [IO.File]::ReadAllText($Path) } catch { return 0 }
    $count = 0
    foreach ($line in ($text -split "`n")) {
        $match = [regex]::Match($line, '^\s*(?<ts>\d+(?:\.\d+)?)\s+')
        if (-not $match.Success) { continue }
        $tsMs = [double]::Parse($match.Groups['ts'].Value, [Globalization.CultureInfo]::InvariantCulture) * 1000.0
        if ($tsMs -lt ($StartDeviceEpochMs - 1000.0)) { continue }
        if ($line -match 'Sync completed successfully for (?:backup )?transaction') { $count++ }
    }
    return $count
}

function Write-Timeline {
    param(
        [string]$Path, [string]$EffectiveRunId, [long]$StartTicks, [double]$Frequency,
        [string]$StartUtc, [long]$TapTicks, [string]$TapUtc,
        [int]$ObservationTimeoutSeconds, [int]$SampleIntervalMilliseconds,
        [double]$PhoneTapEpochMs, [double]$WatchTapEpochMs
    )
    @{
        run_id = $EffectiveRunId; start_ticks = $StartTicks; frequency = $Frequency
        start_utc = $StartUtc; tap_ticks = $TapTicks; tap_utc = $TapUtc
        phone_tap_device_epoch_ms = $PhoneTapEpochMs
        watch_tap_device_epoch_ms = $WatchTapEpochMs
        observation_timeout_s = $ObservationTimeoutSeconds
        sample_interval_ms = $SampleIntervalMilliseconds
    } | ConvertTo-Json | Set-Content -LiteralPath $Path -Encoding utf8
}

function Test-SampleHasPhase {
    param($Sample, [string]$Phase)
    return [bool](@($Sample.phases) | Where-Object { $_ -eq $Phase })
}

function Try-Cleanup {
    param([string]$Serial, [string]$Class, [string]$Method, [string]$Label)
    try { Invoke-Instrumentation $Serial $Class $Method $Label | Out-Null }
    catch { Write-Warning "Safe cleanup did not complete on $Serial; evidence is retained. $($_.Exception.Message)" }
}

function Invoke-SelfTest {
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
    $evidence = Join-Path $tempRoot ("ungated-sync-selftest-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $evidence -Force | Out-Null
    $effectiveRunId = 'selftest'
    $baseTicks = 0L
    $frequency = 1000000.0
    $timeline = [pscustomobject]@{
        run_id = $effectiveRunId; start_ticks = $baseTicks; frequency = $frequency
        start_utc = Get-UtcNowIso; tap_ticks = 0; tap_utc = Get-UtcNowIso
        observation_timeout_s = 60; sample_interval_ms = 25
    }
    $timeline | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $evidence 'timeline.json') -Encoding utf8
    $clockPath = Join-Path $evidence 'clock-alignment.jsonl'
    foreach ($device in @('phone', 'watch')) {
        Add-JsonLine -Path $clockPath -Record @{
            kind = 'sample'; device = $device; serial = "emulator-$device"
            host_utc_ms = 1000; device_epoch_ms = 1000; rtt_ms = 1; precision_ms = 1; offset_ms = 0
        }
    }
    $phoneSamples = Join-Path $evidence 'samples-phone.jsonl'
    $watchSamples = Join-Path $evidence 'samples-watch.jsonl'
    $profile1 = "E2E-$effectiveRunId-1"
    $profile2 = "E2E-$effectiveRunId-2"
    Add-JsonLine -Path $phoneSamples -Record @{ kind='sample'; device='phone'; sequence=0; start_ticks=900000; end_ticks=1100000; start_utc=''; end_utc=''; window_ms=200; dump_ok=$true; phases=@('CONNECTING'); profiles=@($profile1); visible_text='Connecting'; xml_saved=$null }
    Add-JsonLine -Path $watchSamples -Record @{ kind='sample'; device='watch'; sequence=0; start_ticks=1000000; end_ticks=1200000; start_utc=''; end_utc=''; window_ms=200; dump_ok=$true; phases=@('CONNECTING'); profiles=@($profile1); visible_text='Connecting'; xml_saved=$null }
    Add-JsonLine -Path $phoneSamples -Record @{ kind='sample'; device='phone'; sequence=1; start_ticks=1900000; end_ticks=2100000; start_utc=''; end_utc=''; window_ms=200; dump_ok=$true; phases=@('PROCESSING'); profiles=@($profile1); visible_text='Processing data'; xml_saved=$null }
    Add-JsonLine -Path $watchSamples -Record @{ kind='sample'; device='watch'; sequence=1; start_ticks=2250000; end_ticks=2400000; start_utc=''; end_utc=''; window_ms=150; dump_ok=$true; phases=@('PROCESSING'); profiles=@($profile1); visible_text='Processing data'; xml_saved=$null }
    Add-JsonLine -Path $phoneSamples -Record @{ kind='sample'; device='phone'; sequence=2; start_ticks=5000000; end_ticks=5200000; start_utc=''; end_utc=''; window_ms=200; dump_ok=$true; phases=@('COMPLETED'); profiles=@($profile2); visible_text='Sync complete'; xml_saved=$null }
    $publicationPath = Join-Path $evidence 'publication-events.jsonl'
    foreach ($event in @(
        @{ device='watch'; device_epoch_ms=950; shown_phase='CONNECTING'; requested_phase='CONNECTING'; profile=$profile1 },
        @{ device='watch'; device_epoch_ms=2200; shown_phase='PROCESSING'; requested_phase='PROCESSING'; profile=$profile1 },
        @{ device='watch'; device_epoch_ms=5050; shown_phase='COMPLETED'; requested_phase='COMPLETED'; profile=$profile2 }
    )) {
        Add-JsonLine -Path $publicationPath -Record @{
            kind='ui_publication'; source='SyncUiPhase'; device=$event.device
            device_epoch_ms=$event.device_epoch_ms; shown_phase=$event.shown_phase
            requested_phase=$event.requested_phase; profile=$event.profile; raw='synthetic'
        }
    }
    $lifecyclePath = Join-Path $evidence 'sync-lifecycle-events.jsonl'
    $profile1Id = Get-RunProfileId $effectiveRunId 0
    $profile2Id = Get-RunProfileId $effectiveRunId 1
    foreach ($event in @(
        @{ device='phone'; event='start'; ts=800; tx='tx-1' },
        @{ device='phone'; event='complete'; ts=1500; tx='tx-1' },
        @{ device='phone'; event='start'; ts=1800; tx='tx-2' },
        @{ device='phone'; event='complete'; ts=2450; tx='tx-2' },
        @{ device='phone'; event='start'; ts=4900; tx='tx-3' },
        @{ device='phone'; event='complete'; ts=5400; tx='tx-3' },
        @{ device='watch'; event='request'; ts=700; tx='tx-1' },
        @{ device='watch'; event='complete'; ts=1600; tx='tx-1' },
        @{ device='watch'; event='profile_binding'; ts=850; tx='tx-1'; profileId=$profile1Id },
        @{ device='watch'; event='request'; ts=1700; tx='tx-2' },
        @{ device='watch'; event='complete'; ts=2500; tx='tx-2' },
        @{ device='watch'; event='profile_binding'; ts=1850; tx='tx-2'; profileId=$profile1Id },
        @{ device='watch'; event='request'; ts=4800; tx='tx-3' },
        @{ device='watch'; event='complete'; ts=5500; tx='tx-3' },
        @{ device='watch'; event='profile_binding'; ts=4950; tx='tx-3'; profileId=$profile2Id }
    )) {
        $record = @{ kind='lifecycle'; event=$event.event; device=$event.device; device_epoch_ms=$event.ts; transaction_id=$event.tx; raw='synthetic' }
        if ($event.ContainsKey('profileId')) { $record.profile_id = $event.profileId }
        Add-JsonLine -Path $lifecyclePath -Record $record
    }
    $report = Invoke-Analysis $evidence
    $rows = @{}
    foreach ($row in $report.comparisons) { $rows["$($row.profile)|$($row.phase)"] = $row }
    function Assert-Condition([bool]$Condition, [string]$Message) {
        if (-not $Condition) { throw "SELF-TEST FAILED: $Message" }
    }
    Assert-Condition ($rows["$profile1|CONNECTING"].classification -eq 'indistinguishable_at_sampling_resolution') 'Overlapping CONNECTING windows must be indistinguishable.'
    Assert-Condition ($rows["$profile1|PROCESSING"].classification -eq 'phone_first_observed') 'Disjoint PROCESSING windows must report phone-first observation.'
    Assert-Condition ([math]::Abs([double]$rows["$profile1|PROCESSING"].observed_order_gap_lower_bound_ms - 150.0) -lt 0.01) 'PROCESSING gap lower bound must be 150 ms.'
    Assert-Condition ($rows["$profile2|COMPLETED"].classification -eq 'publication_but_other_device_unobserved') 'Watch-only publication must not be compared as a device pair.'
    Assert-Condition ($report.false_simultaneity_guard -eq $true) 'False-simultaneity guard must be enabled.'
    Assert-Condition ($report.limitations.Count -ge 4) 'Limitations must be reported.'
    Assert-Condition ($rows["$profile1|CONNECTING"].phone_transaction.transaction_id -eq 'tx-1') 'Phone CONNECTING must resolve transaction tx-1.'
    Assert-Condition ($rows["$profile1|PROCESSING"].phone_transaction.transaction_id -eq 'tx-2') 'Phone PROCESSING must resolve transaction tx-2.'
    Assert-Condition ($rows["$profile2|COMPLETED"].phone_transaction.transaction_id -eq 'tx-3') 'Phone COMPLETED must resolve transaction tx-3.'
    Assert-Condition ([math]::Abs([double]$rows["$profile1|PROCESSING"].watch_publication_to_first_observation_ms - 50.0) -lt 0.01) 'Watch publication-to-observation latency must be 50 ms in the fixture.'
    Assert-Condition ($rows["$profile1|CONNECTING"].watch_publication.transaction_id -eq 'tx-1') 'Watch CONNECTING publication must resolve transaction tx-1.'
    Assert-Condition ($rows["$profile1|PROCESSING"].watch_publication.transaction_id -eq 'tx-2') 'Watch PROCESSING publication must resolve transaction tx-2.'
    Assert-Condition ($report.clock_alignment.phone.available -eq $true) 'Clock alignment must be reported for phone.'
    $textPath = Join-Path $evidence 'timing-comparison.txt'
    Assert-Condition (Test-Path -LiteralPath $textPath) 'Human-readable timing report must exist.'
    $text = Get-Content -Raw -LiteralPath $textPath
    Assert-Condition ($text -match 'classification=phone_first_observed') 'Human-readable report must contain the observed-order classification.'
    Assert-Condition ($text -match 'LIMITATIONS') 'Human-readable report must contain limitations.'
    Write-Host "SELF_TEST_PASS evidence=$evidence"
    $resolved = [IO.Path]::GetFullPath($evidence)
    if ($resolved.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $resolved -Recurse -Force -ErrorAction SilentlyContinue
    }
}
function Invoke-Run {
    if (-not (Test-Path -LiteralPath $AdbPath)) { throw "Explicit Android SDK adb missing: $AdbPath" }
    if ($PhoneEmulatorSerial -eq $WearEmulatorSerial) { throw 'Phone and Wear serials must be different.' }
    $effectiveRunId = if ([string]::IsNullOrWhiteSpace($RunId)) { [guid]::NewGuid().ToString('N') } else { $RunId }
    $script:RunId = $effectiveRunId
    $evidenceRoot = if ([string]::IsNullOrWhiteSpace($EvidenceRoot)) {
        Join-Path $script:RepoRoot 'build/wod_session/multi-profile-ungated-sync'
    } else { $EvidenceRoot }
    $evidence = if ([string]::IsNullOrWhiteSpace($EvidencePath)) { Join-Path $evidenceRoot $effectiveRunId } else { $EvidencePath }
    $script:evidence = $evidence
    New-Item -ItemType Directory -Path $evidence -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $evidence 'samples/phone') -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $evidence 'samples/watch') -Force | Out-Null
    $timelinePath = Join-Path $evidence 'timeline.json'
    $clockPath = Join-Path $evidence 'clock-alignment.jsonl'
    $startTicks = Get-MonotonicTicks
    $frequency = [double][Diagnostics.Stopwatch]::Frequency
    $startUtc = Get-UtcNowIso
    $tapTicks = 0L
    $tapUtc = ''
    $phoneTapEpochMs = 0.0
    $watchTapEpochMs = 0.0
    Write-Timeline -Path $timelinePath -EffectiveRunId $effectiveRunId -StartTicks $startTicks -Frequency $frequency `
        -StartUtc $startUtc -TapTicks $tapTicks -TapUtc $tapUtc -ObservationTimeoutSeconds $ObservationTimeoutSeconds `
        -SampleIntervalMilliseconds $SampleIntervalMilliseconds -PhoneTapEpochMs $phoneTapEpochMs -WatchTapEpochMs $watchTapEpochMs
    $samplerStopPath = Join-Path $evidence 'sampler.stop'
    $phoneSampler = $null
    $watchSampler = $null
    $phoneLog = $null
    $watchLog = $null
    $preflightPassed = $false
    $profilesPrepared = $false
    $wearReceiptCreated = $false
    $streamsStarted = $false
    $runError = $null
    try {
        Assert-Emulator $PhoneEmulatorSerial $ExpectedPhoneAvdName $false
        Assert-Emulator $WearEmulatorSerial $ExpectedWearAvdName $true
        $phoneInfo = Assert-Installed $PhoneEmulatorSerial 'phone'
        $watchInfo = Assert-Installed $WearEmulatorSerial 'watch'
        Assert-Ungated $PhoneEmulatorSerial 'phone'
        Assert-Ungated $WearEmulatorSerial 'watch'
        @(
            "run_id=$effectiveRunId",
            "app_package=$AppPackage",
            "phone_serial=$PhoneEmulatorSerial phone_avd=$ExpectedPhoneAvdName version=$($phoneInfo.VersionName) code=$($phoneInfo.VersionCode) updated=$($phoneInfo.LastUpdateTime)",
            "watch_serial=$WearEmulatorSerial watch_avd=$ExpectedWearAvdName version=$($watchInfo.VersionName) code=$($watchInfo.VersionCode) updated=$($watchInfo.LastUpdateTime)",
            'install=false pm_clear=false uninstall=false',
            'gated=false production_hooks=false'
        ) | Set-Content -LiteralPath (Join-Path $evidence 'device-identity.txt') -Encoding utf8
        Invoke-Adb $WearEmulatorSerial @('shell', 'monkey', '-p', $AppPackage, '1') | Out-Null
        Invoke-Instrumentation $WearEmulatorSerial $script:WearTestClass 'assertRunReceiptAbsent' 'wear-receipt-collision-guard' | Out-Null
        Invoke-Instrumentation $PhoneEmulatorSerial $script:PhoneTestClass 'assertTestProfilesAbsentBeforeRun' 'phone-collision-guard' | Out-Null
        Invoke-Instrumentation $WearEmulatorSerial $script:WearTestClass 'assertTestProfilesAbsentBeforeProductionSync' 'wear-collision-guard' | Out-Null
        $preflightPassed = $true
        try { Save-DeviceScreenshot $PhoneEmulatorSerial (Join-Path $evidence 'before-observation-phone.png') } catch { Write-Warning "Pre-observation phone screenshot failed: $($_.Exception.Message)" }
        try { Save-DeviceScreenshot $WearEmulatorSerial (Join-Path $evidence 'before-observation-watch.png') } catch { Write-Warning "Pre-observation watch screenshot failed: $($_.Exception.Message)" }
        Invoke-Adb $WearEmulatorSerial @('shell', 'monkey', '-p', $AppPackage, '1') | Out-Null
        Invoke-Instrumentation $PhoneEmulatorSerial $script:PhoneTestClass 'prepareTwoProfilesForManualSyncVisualCapture' 'phone-profile-setup' | Out-Null
        $profilesPrepared = $true
        Invoke-Instrumentation $PhoneEmulatorSerial $script:PhoneTestClass 'captureManualSyncWorkBaseline' 'phone-manual-sync-baseline' | Out-Null
        Invoke-Adb $WearEmulatorSerial @('shell', 'monkey', '-p', $AppPackage, '1') | Out-Null
        Invoke-Adb $PhoneEmulatorSerial @('shell', 'monkey', '-p', $AppPackage, '1') | Out-Null
        $syncAction = Wait-ForUiNode $PhoneEmulatorSerial 'content-desc="(Sync with watch)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' $AppReadyTimeoutSeconds 'Production phone sync action'
        $bounds = $syncAction.Match
        $tapX = [int](([int]$bounds.Groups[2].Value + [int]$bounds.Groups[4].Value) / 2)
        $tapY = [int](([int]$bounds.Groups[3].Value + [int]$bounds.Groups[5].Value) / 2)
        $null = Get-DeviceClockSample $PhoneEmulatorSerial 'phone' $clockPath
        $null = Get-DeviceClockSample $WearEmulatorSerial 'watch' $clockPath
        $phoneLog = Start-LogStream $PhoneEmulatorSerial (Join-Path $evidence 'phone-sync.log') (Join-Path $evidence 'phone-logcat.err.log')
        $watchLog = Start-LogStream $WearEmulatorSerial (Join-Path $evidence 'watch-sync.log') (Join-Path $evidence 'watch-logcat.err.log')
        $phoneStreamClock = Get-DeviceClockSample $PhoneEmulatorSerial 'phone' $clockPath
        $watchStreamClock = Get-DeviceClockSample $WearEmulatorSerial 'watch' $clockPath
        Add-JsonLine -Path $clockPath -Record @{ kind='stream_start'; device='phone'; device_epoch_ms=$phoneStreamClock.DeviceEpochMs; host_utc_ms=$phoneStreamClock.HostUtcMs }
        Add-JsonLine -Path $clockPath -Record @{ kind='stream_start'; device='watch'; device_epoch_ms=$watchStreamClock.DeviceEpochMs; host_utc_ms=$watchStreamClock.HostUtcMs }
        $streamsStarted = $true
        $phoneSampler = Start-SamplerProcess -Device 'phone' -Serial $PhoneEmulatorSerial -EvidenceDir $evidence -StopPath $samplerStopPath `
            -TimeoutSeconds $ObservationTimeoutSeconds -IntervalMilliseconds $SampleIntervalMilliseconds -EffectiveRunId $effectiveRunId
        $watchSampler = Start-SamplerProcess -Device 'watch' -Serial $WearEmulatorSerial -EvidenceDir $evidence -StopPath $samplerStopPath `
            -TimeoutSeconds $ObservationTimeoutSeconds -IntervalMilliseconds $SampleIntervalMilliseconds -EffectiveRunId $effectiveRunId
        Wait-ForSamplerReady $phoneSampler
        Wait-ForSamplerReady $watchSampler
        Start-Sleep -Milliseconds 150
        $phoneTapClock = Get-DeviceClockSample $PhoneEmulatorSerial 'phone' $clockPath
        $watchTapClock = Get-DeviceClockSample $WearEmulatorSerial 'watch' $clockPath
        $phoneTapEpochMs = $phoneTapClock.DeviceEpochMs
        $watchTapEpochMs = $watchTapClock.DeviceEpochMs
        $tapTicks = Get-MonotonicTicks
        $tapUtc = Get-UtcNowIso
        Write-Timeline -Path $timelinePath -EffectiveRunId $effectiveRunId -StartTicks $startTicks -Frequency $frequency `
            -StartUtc $startUtc -TapTicks $tapTicks -TapUtc $tapUtc -ObservationTimeoutSeconds $ObservationTimeoutSeconds `
            -SampleIntervalMilliseconds $SampleIntervalMilliseconds -PhoneTapEpochMs $phoneTapEpochMs -WatchTapEpochMs $watchTapEpochMs
        Invoke-Adb $PhoneEmulatorSerial @('shell', 'input', 'tap', "$tapX", "$tapY") | Out-Null
        $deadline = [DateTimeOffset]::UtcNow.AddSeconds($ObservationTimeoutSeconds)
        $observationStartedAt = [DateTimeOffset]::UtcNow
        $lastSignature = ''
        $lastChange = [DateTimeOffset]::UtcNow
        while ([DateTimeOffset]::UtcNow -lt $deadline) {
            Start-Sleep -Milliseconds 200
            $phoneSamples = @(Read-JsonLines $phoneSampler.OutputPath | Where-Object { $_.kind -eq 'sample' })
            $watchSamples = @(Read-JsonLines $watchSampler.OutputPath | Where-Object { $_.kind -eq 'sample' })
            $phoneLatest = if ($phoneSamples.Count -gt 0) { $phoneSamples[-1] } else { $null }
            $watchLatest = if ($watchSamples.Count -gt 0) { $watchSamples[-1] } else { $null }
            $signature = ''
            if ($null -ne $phoneLatest) { $signature += 'P:' + (@($phoneLatest.phases) -join '+') + '|' + (@($phoneLatest.profiles) -join '+') }
            if ($null -ne $watchLatest) { $signature += 'W:' + (@($watchLatest.phases) -join '+') + '|' + (@($watchLatest.profiles) -join '+') }
            if ($signature -ne $lastSignature) { $lastSignature = $signature; $lastChange = [DateTimeOffset]::UtcNow }
            $phoneComplete = [bool](@($phoneSamples | Where-Object { Test-SampleHasPhase $_ 'COMPLETED' }).Count -gt 0)
            $watchComplete = [bool](@($watchSamples | Where-Object { Test-SampleHasPhase $_ 'COMPLETED' }).Count -gt 0)
            $phoneLogCount = Get-LogCompletionCount (Join-Path $evidence 'phone-sync.log') $phoneStreamClock.DeviceEpochMs
            $watchLogCount = Get-LogCompletionCount (Join-Path $evidence 'watch-sync.log') $watchStreamClock.DeviceEpochMs
            $quietSeconds = ([DateTimeOffset]::UtcNow - $lastChange).TotalSeconds
            $elapsedSeconds = ([DateTimeOffset]::UtcNow - $observationStartedAt).TotalSeconds
            # Hierarchy completion on both devices is the strong stop. Log-only completion is a
            # fallback: it requires at least two completed transactions on both sides, three quiet
            # seconds, and at least eight seconds after the tap so a fast first profile cannot end
            # the observation before later profiles have started.
            if (($phoneComplete -and $watchComplete -and $quietSeconds -ge 2.0) -or
                ($phoneLogCount -ge 2 -and $watchLogCount -ge 2 -and $quietSeconds -ge 3.0 -and $elapsedSeconds -ge 8.0)) {
                break
            }
        }
        [IO.File]::WriteAllText($samplerStopPath, 'stop')
        foreach ($sampler in @($phoneSampler, $watchSampler)) {
            $samplerDeadline = [DateTimeOffset]::UtcNow.AddSeconds(10)
            while (-not $sampler.Process.HasExited -and [DateTimeOffset]::UtcNow -lt $samplerDeadline) { Start-Sleep -Milliseconds 100 }
            if (-not $sampler.Process.HasExited) { Stop-OwnedProcess $sampler.Process }
        }
        Invoke-Instrumentation $PhoneEmulatorSerial $script:PhoneTestClass 'waitForManualSyncCompletion' 'phone-manual-sync-verified' | Out-Null
        Invoke-Instrumentation $WearEmulatorSerial $script:WearTestClass 'verifyBothProductionSyncedStoresAndCleanup' 'wear-receipt-verify-cleanup' | Out-Null
        $instrumentationReceiptLog = Get-Content -Raw -LiteralPath (Join-Path $evidence 'wear-receipt-verify-cleanup.instrumentation.log')
        $receiptLog = (Invoke-Adb $WearEmulatorSerial @('logcat', '-d', '-v', 'epoch', '-s', 'MultiProfileSyncE2E:I', '*:S')).Output -join "`n"
        $receiptLog | Set-Content -LiteralPath (Join-Path $evidence 'wear-receipt-logcat.log') -Encoding utf8
        $correlatedReceiptPattern = "WEAR_RECEIPT run=$([regex]::Escape($effectiveRunId)) timestamp_ms=(\d+)"
        if ($instrumentationReceiptLog -match $correlatedReceiptPattern) {
            $receiptMs = $Matches[1]
        } elseif ($receiptLog -match $correlatedReceiptPattern) {
            $receiptMs = $Matches[1]
        } else {
            $receiptMs = $null
        }
        if ($null -eq $receiptMs) { throw 'Wear verification returned no correlated receipt; post-sync evidence is invalid.' }
        $wearReceiptCreated = $true
        Invoke-Instrumentation $WearEmulatorSerial $script:WearTestClass 'verifyPersistedReceipt' 'wear-persisted-receipt' | Out-Null
        $persistedReceiptLog = Get-Content -Raw -LiteralPath (Join-Path $evidence 'wear-persisted-receipt.instrumentation.log')
        $persistedReceiptPattern = "WEAR_PERSISTED_RECEIPT run=$([regex]::Escape($effectiveRunId)) timestamp_ms=(\d+)"
        if ($persistedReceiptLog -match $persistedReceiptPattern) {
            $persistedReceiptMs = $Matches[1]
        } else {
            $persistedReceiptMs = $null
        }
        if ($persistedReceiptMs -ne $receiptMs) {
            throw 'Persisted Wear receipt did not exactly match run and timestamp; refusing receipt-backed evidence label.'
        }
        "verified_wear_receipt_ms=$receiptMs run_id=$effectiveRunId" | Set-Content -LiteralPath (Join-Path $evidence 'verified-wear-receipt.txt') -Encoding utf8
        Invoke-Instrumentation $WearEmulatorSerial $script:WearTestClass 'removeRunOwnedReceipt' 'wear-receipt-cleanup' | Out-Null
        $wearReceiptCreated = $false
        Invoke-Instrumentation $PhoneEmulatorSerial $script:PhoneTestClass 'cleanupOnlyRunOwnedPhoneProfiles' 'phone-cleanup' | Out-Null
        $profilesPrepared = $false
    } catch {
        $runError = $_
    } finally {
        try { if (-not (Test-Path -LiteralPath $samplerStopPath)) { [IO.File]::WriteAllText($samplerStopPath, 'stop') } } catch { }
        foreach ($sampler in @($phoneSampler, $watchSampler)) {
            if ($null -eq $sampler) { continue }
            $samplerDeadline = [DateTimeOffset]::UtcNow.AddSeconds(10)
            while (-not $sampler.Process.HasExited -and [DateTimeOffset]::UtcNow -lt $samplerDeadline) { Start-Sleep -Milliseconds 100 }
            if (-not $sampler.Process.HasExited) { Stop-OwnedProcess $sampler.Process }
        }
        if ($streamsStarted) {
            try { $null = Get-DeviceClockSample $PhoneEmulatorSerial 'phone' $clockPath } catch { }
            try { $null = Get-DeviceClockSample $WearEmulatorSerial 'watch' $clockPath } catch { }
            try { $null = Get-DeviceClockSample $PhoneEmulatorSerial 'phone' $clockPath } catch { }
            try { $null = Get-DeviceClockSample $WearEmulatorSerial 'watch' $clockPath } catch { }
        }
        Stop-OwnedProcess $phoneLog
        Stop-OwnedProcess $watchLog
        Write-Timeline -Path $timelinePath -EffectiveRunId $effectiveRunId -StartTicks $startTicks -Frequency $frequency `
            -StartUtc $startUtc -TapTicks $tapTicks -TapUtc $tapUtc -ObservationTimeoutSeconds $ObservationTimeoutSeconds `
            -SampleIntervalMilliseconds $SampleIntervalMilliseconds -PhoneTapEpochMs $phoneTapEpochMs -WatchTapEpochMs $watchTapEpochMs
        if ($null -ne $runError -and $preflightPassed) {
            if ($profilesPrepared) {
                Try-Cleanup $WearEmulatorSerial $script:WearTestClass 'cleanupOwnedProfilesAfterFailedPairedRun' 'wear-final-cleanup'
                Try-Cleanup $PhoneEmulatorSerial $script:PhoneTestClass 'cleanupOnlyRunOwnedPhoneProfiles' 'phone-final-cleanup'
            }
            if ($wearReceiptCreated) {
                Try-Cleanup $WearEmulatorSerial $script:WearTestClass 'removeRunOwnedReceipt' 'wear-receipt-cleanup-on-failure'
            }
            foreach ($device in @(@{ Serial = $PhoneEmulatorSerial; Name = 'phone' }, @{ Serial = $WearEmulatorSerial; Name = 'watch' })) {
                try {
                    (Invoke-Adb $device.Serial @('logcat', '-d', '-v', 'epoch')).Output |
                        Set-Content (Join-Path $evidence "$($device.Name)-full-logcat.log") -Encoding utf8
                } catch { }
            }
        }
        $analysisError = $null
        try {
            $artifacts = Export-ObservationArtifacts $evidence $effectiveRunId
            $report = Invoke-Analysis $evidence
            Write-Host "TIMING_REPORT $evidence/timing-comparison.json"
        } catch {
            $analysisError = $_
            Write-Warning "Timing analysis failed: $($_.Exception.Message)"
        }
    }
    if ($null -ne $runError) { throw $runError }
    if ($null -ne $analysisError) { throw $analysisError }
    Write-Host "PASS run_id=$effectiveRunId evidence=$evidence"
}

if ($SamplerWorker) {
    Invoke-SamplerLoop
    return
}

switch ($Mode.ToLowerInvariant()) {
    'self-test' { Invoke-SelfTest }
    'analyze' {
        if ([string]::IsNullOrWhiteSpace($EvidencePath)) { throw 'Analyze mode requires -EvidencePath pointing at an evidence directory.' }
        $report = Invoke-Analysis $EvidencePath
        Write-Host "ANALYZE_PASS $EvidencePath/timing-comparison.json comparisons=$($report.comparisons.Count)"
    }
    'run' { Invoke-Run }
    default { throw "Unknown -Mode '$Mode'. Use run, analyze, or self-test." }
}



















