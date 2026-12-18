param(
    [Parameter(Mandatory = $true)][ValidatePattern('^emulator-\d+$')][string]$PhoneEmulatorSerial,
    [Parameter(Mandatory = $true)][ValidatePattern('^emulator-\d+$')][string]$WearEmulatorSerial,
    [string]$ExpectedPhoneAvdName = 'Medium_Phone',
    [string]$ExpectedWearAvdName = 'codex_recurring_sync_20261115',
    [string]$AppPackage = 'com.gabstra.myworkoutassistant.debug',
    [string]$ApkDirectory,
    [ValidatePattern('^[A-Za-z0-9_-]{1,48}$')][string]$RunId,
    [ValidateRange(15, 600)][int]$GateTimeoutSeconds = 90,
    [int]$GateCaptureTimeoutSeconds = 240,
    [ValidateRange(1, 30)][int]$GateQuiescenceSeconds = 3
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $PSScriptRoot 'android_environment.ps1')
$adbPath = Resolve-AndroidAdbPath -RepoRoot $repoRoot
if (-not $adbPath -or -not (Test-Path -LiteralPath $adbPath)) { throw "Android SDK adb missing: $adbPath" }
$wearClass = 'com.gabstra.myworkoutassistant.e2e.MultiProfilePairedSyncWearE2ETest'
$phoneClass = 'com.gabstra.myworkoutassistant.e2e.MultiProfilePairedSyncE2ETest'
if ([string]::IsNullOrWhiteSpace($RunId)) { $RunId = [guid]::NewGuid().ToString('N') }
$gateToken = [guid]::NewGuid().ToString('N')
$gateTimeoutMillis = $GateTimeoutSeconds * 1000
# Every phase the staged sync loader can naturally publish on either device. Arming covers all of
# them so a real intermediate stage is captured instead of silently passing as completion-only.
$expectedGatePhases = @('CONNECTING','TRANSFERRING','PROCESSING','COMPLETED')
# Bounded window for the freshly published stage to finish navigating/recomposing while held.
$GateRenderTimeoutSeconds = 10
$receiptName = ".multi_profile_sync_receipt_$RunId"
$evidence = Join-Path $repoRoot "build/wod_session/multi-profile-paired-sync/$RunId"
New-Item -ItemType Directory -Path $evidence -Force | Out-Null

function Invoke-Adb {
    param([string]$Serial, [string[]]$Arguments)
    $result = & $adbPath -s $Serial @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) { throw "adb -s $Serial $($Arguments -join ' ') failed (exit=$code): $($result -join "`n")" }
    return [pscustomobject]@{ Output = @($result); ExitCode = $code }
}

function Assert-Emulator {
    param([string]$Serial, [string]$ExpectedAvd, [bool]$Wear)
    $device = (& $adbPath devices) | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+device$" } | Select-Object -First 1
    if (-not $device) { throw "Explicit target '$Serial' is not connected and ready." }
    $qemu = ((Invoke-Adb $Serial @('shell','getprop','ro.kernel.qemu')).Output -join '').Trim()
    $boot = ((Invoke-Adb $Serial @('shell','getprop','sys.boot_completed')).Output -join '').Trim()
    $avd = ((Invoke-Adb $Serial @('shell','getprop','ro.boot.qemu.avd_name')).Output -join '').Trim()
    $characteristics = ((Invoke-Adb $Serial @('shell','getprop','ro.build.characteristics')).Output -join '').Trim()
    if ($qemu -ne '1' -or $boot -ne '1' -or $avd -ne $ExpectedAvd) {
        throw "Refusing nonmatching target $Serial (qemu=$qemu boot=$boot avd=$avd; expected $ExpectedAvd)."
    }
    if (($characteristics -match 'watch') -ne $Wear) { throw "Refusing wrong device kind at $Serial ($characteristics)." }
    $endpoint = (Invoke-Adb $Serial @('shell','am','broadcast','-a','com.google.android.gms.wearable.EMULATOR','--es','operation','get-pairing-status')).Output -join "`n"
    if ($endpoint -notmatch 'result=1' -or ($Wear -and $endpoint -notmatch 'Peer:\[[^\]]+,true,true\]')) {
        throw "Wear emulator pairing not proven for $Serial`: $endpoint"
    }
}

function Install-Preserved {
    param([string]$Serial, [string]$Apk)
    $path = if ([IO.Path]::IsPathRooted($Apk)) { $Apk } else { Join-Path $repoRoot $Apk }
    if (-not (Test-Path -LiteralPath $path)) { throw "Prebuilt APK missing (runner never builds): $path" }
    (Invoke-Adb $Serial @('install','-r',$path)).Output | Out-Host
}

function Invoke-Instrumentation {
    param(
        [string]$Serial,
        [string]$TestPackage,
        [string]$Class,
        [string]$Method,
        [string]$Label,
        [hashtable]$ExtraArguments = @{}
    )
    $selector = "$Class#$Method"
    $runner = "$TestPackage.test/androidx.test.runner.AndroidJUnitRunner"
    $instrumentArgs = @('shell','am','instrument','-w','-r','-e','class',$selector,'-e','run_id',$RunId)
    foreach ($key in $ExtraArguments.Keys) {
        $instrumentArgs += @('-e', [string]$key, [string]$ExtraArguments[$key])
    }
    $instrumentArgs += $runner
    $instrumentation = Invoke-Adb $Serial $instrumentArgs
    $output = $instrumentation.Output
    $code = $instrumentation.ExitCode
    $stamp = [DateTimeOffset]::UtcNow.ToString('o')
    @("timestamp_utc=$stamp","serial=$Serial","selector=$selector","run_id=$RunId","exit=$code",'',$output) |
        Set-Content -LiteralPath (Join-Path $evidence "$Label.instrumentation.log") -Encoding utf8
    $text = $output -join "`n"
    if ($code -ne 0 -or $text -notmatch '(?m)^\s*OK \([1-9]\d* tests?\)' -or
        $text -match 'FAILURES!!!|INSTRUMENTATION_FAILED|Process crashed') {
        throw "$Label instrumentation failed. See $evidence."
    }
    return $text
}
function Capture-Evidence {
    param([string]$Phase)
    foreach ($target in @(@{Serial=$PhoneEmulatorSerial;Name='phone'},@{Serial=$WearEmulatorSerial;Name='watch'})) {
        $captured = [DateTimeOffset]::UtcNow
        $stamp = $captured.ToString('yyyyMMddTHHmmss.fffZ')
        $path = Join-Path $evidence "$stamp-$Phase-$($target.Name).png"
        $process = [Diagnostics.Process]::new()
        $process.StartInfo = [Diagnostics.ProcessStartInfo]::new()
        $process.StartInfo.FileName = $adbPath
        $process.StartInfo.Arguments = "-s $($target.Serial) exec-out screencap -p"
        $process.StartInfo.UseShellExecute = $false
        $process.StartInfo.RedirectStandardOutput = $true
        $process.StartInfo.RedirectStandardError = $true
        if (-not $process.Start()) { throw "Could not start adb screenshot for $($target.Serial)." }
        $file = [IO.File]::Create($path)
        try { $process.StandardOutput.BaseStream.CopyTo($file) } finally { $file.Dispose() }
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) { throw "Screenshot failed for $($target.Serial): $($process.StandardError.ReadToEnd())" }
        (Invoke-Adb $target.Serial @('shell','uiautomator','dump','/sdcard/window.xml')).Output | Out-Null
        $hierarchy = (Invoke-Adb $target.Serial @('shell','cat','/sdcard/window.xml')).Output
        $hierarchy | Set-Content -LiteralPath (Join-Path $evidence "$stamp-$Phase-$($target.Name)-ui.xml") -Encoding utf8
        (Invoke-Adb $target.Serial @('logcat','-d','-v','epoch','-s','MultiProfileSyncE2E:D','DataLayerSync:D','DataLayerListenerService:D','*:S')).Output |
            Set-Content -LiteralPath (Join-Path $evidence "$stamp-$Phase-$($target.Name)-status.log") -Encoding utf8
        $visibleText = [regex]::Matches(($hierarchy -join "`n"), 'text="([^"]*)"') |
            ForEach-Object { [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value) }
        "phase=$Phase device=$($target.Name) serial=$($target.Serial) captured_utc=$($captured.ToString('o')) visible_text=$($visibleText -join '|') verified_wear_receipt_ms=$receiptMs" |
            Add-Content -LiteralPath (Join-Path $evidence 'capture-manifest.txt') -Encoding utf8
    }
}

function Get-UiHierarchy {
    param([string]$Serial,[int]$Attempts = 4)
    $remote = "/sdcard/mwa-sync-$RunId-window.xml"
    $lastDump = ''
    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        # uiautomator leaves the previous /sdcard/window.xml untouched when the window never
        # settles (e.g. an animating overlay). Delete it first so a stale file can never be
        # mistaken for the live screen.
        Invoke-Adb $Serial @('shell','rm','-f',$remote) | Out-Null
        try { $lastDump = ((Invoke-Adb $Serial @('shell','uiautomator','dump',$remote)).Output -join "`n") } catch { $lastDump = $_.Exception.Message }
        try { $xml = ((Invoke-Adb $Serial @('shell','cat', $remote)).Output -join "`n") } catch { $xml = '' }
        if ($xml -match '<hierarchy') { return $xml }
        Start-Sleep -Milliseconds 300
    }
    throw "uiautomator never produced a fresh hierarchy on $Serial (the window likely never settled): $lastDump"
}

function Wait-ForUiNode {
    param(
        [string]$Serial,
        [string]$Pattern,
        [int]$TimeoutSeconds = 30,
        [string]$Description
    )
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastError = $null
    do {
        try {
            $xml = Get-UiHierarchy $Serial
            $match = [regex]::Match($xml, $Pattern)
            if ($match.Success) { return [pscustomobject]@{ Xml=$xml; Match=$match } }
        } catch {
            # A window that is still animating can fail a dump; keep polling until the deadline.
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Milliseconds 500
    } while ([DateTimeOffset]::UtcNow -lt $deadline)
    throw "$Description did not become visible within $TimeoutSeconds seconds. $lastError"
}

function Capture-DeviceSnapshot {
    param([string]$Serial,[string]$Name,[string]$Label,[string]$Xml)
    $text = @([regex]::Matches($Xml, '(?:text|content-desc)="([^"]*)"') |
        ForEach-Object { [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value) })
    $observed = @('Connecting','Transferring data','Processing data','Sync complete') |
        Where-Object { $text -contains $_ }
    $label = if ($observed.Count -gt 0) {
        ($observed -join '+').Replace(' ','-')
    } else {
        'unclassified-visible-state'
    }
    $captured = [DateTimeOffset]::UtcNow
    $stamp = $captured.ToString('yyyyMMddTHHmmss.fffZ')
    $path = Join-Path $evidence "$stamp-observed-$label-$Name.png"
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = [Diagnostics.ProcessStartInfo]::new()
    $process.StartInfo.FileName = $adbPath
    $process.StartInfo.Arguments = "-s $Serial exec-out screencap -p"
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    if (-not $process.Start()) { throw "Could not start adb screenshot for $Name." }
    $file = [IO.File]::Create($path)
    try { $process.StandardOutput.BaseStream.CopyTo($file) } finally { $file.Dispose() }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) { throw "Screenshot failed for $Name`: $($process.StandardError.ReadToEnd())" }
    $Xml | Set-Content -LiteralPath (Join-Path $evidence "$stamp-$Label-$Name-ui.xml") -Encoding utf8
    "phase=observed-$label device=$Name serial=$Serial captured_utc=$($captured.ToString('o')) visible_text=$($text -join '|') verified_wear_receipt_ms=$receiptMs" |
        Add-Content -LiteralPath (Join-Path $evidence 'capture-manifest.txt') -Encoding utf8
}

function Capture-ObservedSyncPhases {
    param([int]$TimeoutSeconds = 45,[int]$SampleIntervalMilliseconds = 50)
    $expected = @('Connecting','Transferring data','Processing data','Sync complete')
    $seen = @{
        phone = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
        watch = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    }
    $timed = @{
        phone = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
        watch = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    }
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    $lastPhases = @{ phone = ''; watch = '' }
    $firstSample = [DateTimeOffset]::UtcNow
    $phaseTimings = [System.Collections.Generic.List[string]]::new()
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        $captures = @()
        foreach ($target in @(@{Serial=$PhoneEmulatorSerial;Name='phone'},@{Serial=$WearEmulatorSerial;Name='watch'})) {
            # Poll logcat first (cheap); only request the expensive UI hierarchy/screencap
            # when a real app phase transition is observed.
            $log = (Invoke-Adb $target.Serial @('logcat','-d','-v','brief','-t','120','-s','PhoneToWatchSyncCoordinator:D','DataLayerListenerService:D','*:S')).Output -join "`n"
            $phaseEvents = @()
            $xml = ''
            $text = @([regex]::Matches($xml, '(?:text|content-desc)="([^"]*)"') | ForEach-Object {
                [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value)
            })
            Invoke-Adb $target.Serial @('shell','uiautomator','dump','/sdcard/window.xml') | Out-Null
            $xml = ((Invoke-Adb $target.Serial @('shell','cat','/sdcard/window.xml')).Output -join "`n")
            $text = @([regex]::Matches($xml, '(?:text|content-desc)="([^"]*)"') | ForEach-Object {
                [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value)
            })
            $devicePhases = @($expected | Where-Object { ($text -join ' ') -match [regex]::Escape($_) })
            # Connecting UI includes the peer/profile suffix; classify by prefix.
            if (($text -join ' ') -match '(?i)\bConnecting(?:\s|Â·)') { $devicePhases = @('Connecting') }
            foreach ($phase in $devicePhases) { [void]$seen[$target.Name].Add($phase) }
            $captures += [pscustomobject]@{ Target=$target; Text=$text; Xml=$xml; Phases=$devicePhases }
        }
        $now = [DateTimeOffset]::UtcNow
        foreach ($snapshot in $captures) {
            $phasesToCapture = @($snapshot.Phases | Where-Object { $lastPhases[$snapshot.Target.Name] -notmatch [regex]::Escape($_) })
            if ($snapshot.Phases.Count -gt 0) {
                foreach ($phase in $snapshot.Phases) {
                    if ($timed[$snapshot.Target.Name].Add($phase)) {
                        $phaseTimings.Add("device=$($snapshot.Target.Name) phase=$phase observed_utc=$($now.ToString('o')) source=ui-hierarchy")
                    }
                }
            }
            if ($phasesToCapture.Count -gt 0) {
                $lastPhases[$snapshot.Target.Name] = $snapshot.Phases -join '|'
                foreach ($phase in $phasesToCapture) {
                    Capture-DeviceSnapshot $snapshot.Target.Serial $snapshot.Target.Name $phase $snapshot.Xml
                }
            }
        }
        if ($seen.phone.Contains('Sync complete') -and $seen.watch.Contains('Sync complete')) { break }
        Start-Sleep -Milliseconds $SampleIntervalMilliseconds
    }
    $coverage = foreach ($device in @('phone','watch')) {
        $missing = @($expected | Where-Object { -not $seen[$device].Contains($_) })
        "$device observed=$(@($seen[$device]) -join ',') missed=$($missing -join ',')"
    }
    $elapsedSeconds = [math]::Round(([DateTimeOffset]::UtcNow - $firstSample).TotalSeconds, 3)
    @("sampling_elapsed_seconds=$elapsedSeconds") + $coverage + @('live_phase_events:') + $phaseTimings |
        Set-Content -LiteralPath (Join-Path $evidence 'phase-coverage.txt') -Encoding utf8
}

function Try-Cleanup([string]$Serial,[string]$Package,[string]$Class,[string]$Method,[string]$Label) {
    try { Invoke-Instrumentation $Serial $Package $Class $Method $Label }
    catch { Write-Warning "Safe cleanup did not complete on $Serial; evidence is retained. $($_.Exception.Message)" }
}

function Remove-OwnedWearReceipt {
    if (-not $wearReceiptCreated) { return }
    try {
        Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'removeRunOwnedReceipt' 'wear-receipt-cleanup'
    } catch {
        Write-Warning "Could not remove this run's Wear receipt; evidence is retained. $($_.Exception.Message)"
    }
}

function Get-RemoteGateFileNames {
    param([string]$Serial)
    $remote = "files/sync_ui_gate/run-$RunId"
    try {
        $result = Invoke-Adb $Serial @('shell','run-as',$AppPackage,'ls',$remote)
        return @($result.Output | ForEach-Object { ($_ -split "`n") } | Where-Object { $_ -match '\S' } | ForEach-Object { $_.Trim() })
    } catch {
        return @()
    }
}

function Get-RemoteTextFile {
    param([string]$Serial,[string]$RemotePath)
    return ((Invoke-Adb $Serial @('exec-out','run-as',$AppPackage,'cat',$RemotePath)).Output -join "`n")
}

function Read-GateRecord {
    param([string]$Serial,[string]$Name)
    return (Get-RemoteTextFile $Serial "files/sync_ui_gate/run-$RunId/$Name" | ConvertFrom-Json)
}

function Read-ReleaseRecord {
    param([string]$Serial,[int]$Index)
    $name = 'release-{0:D6}.json' -f $Index
    try {
        return (Get-RemoteTextFile $Serial "files/sync_ui_gate/run-$RunId/$name" | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Send-GateRelease {
    param([string]$Serial,[string]$Device,[int]$Index)
    $component = "$AppPackage/com.gabstra.myworkoutassistant.shared.datalayer.DebugSyncUiGateReleaseReceiver"
    return (Invoke-Adb $Serial @(
        'shell','am','broadcast',
        '-n',$component,
        '-a','com.gabstra.myworkoutassistant.debug.SYNC_UI_GATE_RELEASE',
        '--es','run_id',$RunId,
        '--es','device',$Device,
        '--ei','index',[string]$Index,
        '--es','token',$gateToken
    )).Output -join "`n"
}

function Wait-GateRelease {
    param([string]$Serial,[int]$Index,[int]$TimeoutSeconds = 10)
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds($TimeoutSeconds)
    do {
        $release = Read-ReleaseRecord $Serial $Index
        if ($null -ne $release) { return $release }
        Start-Sleep -Milliseconds 100
    } while ([DateTimeOffset]::UtcNow -lt $deadline)
    return $null
}

function Get-DeviceEpochSeconds {
    param([string]$Serial)
    $raw = ((Invoke-Adb $Serial @('shell','date','+%s')).Output -join '').Trim()
    return [double]::Parse($raw, [Globalization.CultureInfo]::InvariantCulture)
}

function Read-ActiveGateConfig {
    param([string]$Serial)
    # active.json is the authoritative state the production gate itself reads. It contains
    # the arm token, so never persist or echo this object; callers compare identity in
    # memory and write only redacted proof fields.
    try {
        $text = Get-RemoteTextFile $Serial 'files/sync_ui_gate/active.json'
        if ([string]::IsNullOrWhiteSpace($text)) { return $null }
        return ($text | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Get-FreshGateArmLog {
    param([string]$Serial,[string]$RecordDevice,[double]$NotBeforeEpochSeconds)
    $log = (Invoke-Adb $Serial @('logcat','-d','-v','epoch','-s','SyncUiGate:I','*:S')).Output -join "`n"
    $pattern = '^\s*(?<epoch>\d+(?:\.\d+)?)\s+\d+\s+\d+\s+[VDIWEF]\s+SyncUiGate:\s+' +
        "SYNC_UI_GATE_ARMED device=$([regex]::Escape($RecordDevice)) run=$([regex]::Escape($RunId)) timeout_ms=$gateTimeoutMillis\b" +
        '\s+phases=\[(?<phases>[^\]]*)\]'
    $armLines = @([regex]::Matches($log, $pattern, [Text.RegularExpressions.RegexOptions]::Multiline))
    $freshLines = @($armLines | Where-Object {
        [double]::Parse($_.Groups['epoch'].Value, [Globalization.CultureInfo]::InvariantCulture) -ge ($NotBeforeEpochSeconds - 1.0)
    })
    $freshPhases = @()
    if ($freshLines.Count -gt 0) {
        $freshPhases = @($freshLines[-1].Groups['phases'].Value -split ',' |
            ForEach-Object { $_.Trim() } |
            Where-Object { $_ })
    }
    return [pscustomobject]@{ Total = $armLines.Count; Fresh = $freshLines.Count; Phases = $freshPhases }
}

function Arm-SyncUiGate {
    param([string]$Serial,[string]$Class,[string]$Label,[string]$RecordDevice)
    # Producer/consumer trace for the arm proof:
    #   producer = SyncUiGatePlatformImpl.arm(), which atomically writes
    #              files/sync_ui_gate/active.json and logs SYNC_UI_GATE_ARMED on tag SyncUiGate.
    #   consumer = this script. AndroidJUnitRunner -w -r forwards status/result lines, not the
    #              test's System.out println(), so stdout is deliberately not treated as proof.
    # Read the same authoritative file the production gate consumes, correlate it to this run,
    # device, token, timeout and phase, and only fall back to a fresh device-clock-bounded
    # logcat line. A stale marker from an earlier run cannot satisfy either path.
    $notBeforeEpochSeconds = Get-DeviceEpochSeconds $Serial
    $proofPath = Join-Path $evidence "$Label.gate-proof.txt"
    @("run_id=$RunId", "device=$RecordDevice", 'state=arm-in-progress') |
        Set-Content -LiteralPath $proofPath -Encoding utf8
    # Instrumentation stdout is still written to the evidence log; it is not used as proof.
    $null = Invoke-Instrumentation $Serial $AppPackage $Class 'armSyncUiGateForRun' $Label @{
        gate_token = $gateToken
        gate_timeout_ms = [string]$gateTimeoutMillis
    }
    $config = Read-ActiveGateConfig $Serial
    if ($null -ne $config) {
        $runMatches = [string]$config.runId -ceq $RunId
        $deviceMatches = [string]$config.device -ceq $RecordDevice
        # Token equality is checked in memory only; it never appears in evidence or errors.
        $tokenMatches = [string]$config.token -ceq $gateToken
        $timeoutMatches = [long]$config.timeoutMillis -eq [long]$gateTimeoutMillis
        $phaseNames = @($config.phases | ForEach-Object { [string]$_ })
        $missingArmedPhases = @($expectedGatePhases | Where-Object { $phaseNames -notcontains $_ })
        $unexpectedArmedPhases = @($phaseNames | Where-Object { $expectedGatePhases -notcontains $_ })
        $phaseMatches = ($missingArmedPhases.Count -eq 0) -and ($unexpectedArmedPhases.Count -eq 0)
        $armedAtMs = [long]$config.armedAtUtcMs
        $expiresAtMs = [long]$config.expiresAtUtcMs
        $fresh = (($armedAtMs / 1000.0) -ge ($notBeforeEpochSeconds - 2.0)) -and ($expiresAtMs -gt $armedAtMs)
        if (-not ($runMatches -and $deviceMatches -and $tokenMatches -and $timeoutMatches -and $phaseMatches -and $fresh)) {
            throw ("$Label active gate state is not this run's fresh arm " +
                "(run_match=$runMatches device_match=$deviceMatches token_match=$tokenMatches " +
                "timeout_match=$timeoutMatches phase_match=$phaseMatches fresh=$fresh " +
                "missing_phases=$($missingArmedPhases -join ',') unexpected_phases=$($unexpectedArmedPhases -join ',')).")
        }
        @(
            "run_id=$RunId",
            "device=$RecordDevice",
            'source=active.json',
            "run_match=$runMatches",
            "device_match=$deviceMatches",
            "token_match=$tokenMatches",
            "timeout_ms=$([long]$config.timeoutMillis)",
            "phases=$($phaseNames -join ',')",
            "expected_phases=$($expectedGatePhases -join ',')",
            "missing_armed_phases=$($missingArmedPhases -join ',')",
            "unexpected_armed_phases=$($unexpectedArmedPhases -join ',')",
            "armed_at_utc_ms=$armedAtMs",
            "expires_at_utc_ms=$expiresAtMs",
            "device_not_before_epoch_s=$notBeforeEpochSeconds",
            'instrumentation_stdout_marker=false'
        ) | Set-Content -LiteralPath $proofPath -Encoding utf8
        Write-Host "GATE_ARM_PROOF run_id=$RunId device=$RecordDevice source=active.json"
        return
    }
    $logProof = Get-FreshGateArmLog $Serial $RecordDevice $notBeforeEpochSeconds
    $logMissingPhases = @($expectedGatePhases | Where-Object { $logProof.Phases -notcontains $_ })
    $logUnexpectedPhases = @($logProof.Phases | Where-Object { $expectedGatePhases -notcontains $_ })
    $logPhaseMatches = ($logMissingPhases.Count -eq 0) -and ($logUnexpectedPhases.Count -eq 0)
    if ($logProof.Fresh -lt 1 -or -not $logPhaseMatches) {
        throw ("$Label did not persist readable active gate state and no fresh run/device-correlated " +
            "SyncUiGate arm line with every expected phase was observed " +
            "(fresh=$($logProof.Fresh) total=$($logProof.Total) phases=$($logProof.Phases -join ',') " +
            "missing_phases=$($logMissingPhases -join ',') unexpected_phases=$($logUnexpectedPhases -join ',')).")
    }
    @(
        "run_id=$RunId",
        "device=$RecordDevice",
        'source=logcat',
        "fresh_arm_lines=$($logProof.Fresh)",
        "total_arm_lines=$($logProof.Total)",
        "phases=$($logProof.Phases -join ',')",
        "expected_phases=$($expectedGatePhases -join ',')",
        "device_not_before_epoch_s=$notBeforeEpochSeconds",
        'instrumentation_stdout_marker=false'
    ) | Set-Content -LiteralPath $proofPath -Encoding utf8
    Write-Host "GATE_ARM_PROOF run_id=$RunId device=$RecordDevice source=logcat"
}

function Disarm-SyncUiGate {
    param([string]$Serial,[string]$Class,[string]$Label,[string]$RecordDevice)
    $proofPath = Join-Path $evidence "$Label.gate-proof.txt"
    try {
        @("run_id=$RunId", "device=$RecordDevice", 'state=disarm-in-progress') |
            Set-Content -LiteralPath $proofPath -Encoding utf8
    } catch {
        Write-Warning "$Label could not write disarm start proof; continuing with cleanup. $($_.Exception.Message)"
    }
    try {
        Invoke-Instrumentation $Serial $AppPackage $Class 'disarmSyncUiGate' $Label | Out-Null
        # The disarm producer deletes active.json and the run-scoped gate directory.
        # Read the authoritative state back so a green instrumentation result cannot hide
        # a run-scoped arm that survived the command.
        $config = Read-ActiveGateConfig $Serial
        if ($null -ne $config -and [string]$config.runId -ceq $RunId) {
            throw "$Label disarm returned success but this run's active gate state remains."
        }
        @(
            "run_id=$RunId",
            "device=$RecordDevice",
            'source=active.json',
            'disarmed=true'
        ) | Set-Content -LiteralPath $proofPath -Encoding utf8
    } catch {
        Write-Warning "$Label gate disarm did not complete; run-scoped gate config may remain. $($_.Exception.Message)"
    }
}

function Release-OutstandingGates {
    foreach ($device in @(
        @{Serial=$PhoneEmulatorSerial;Name='phone';RecordDevice='PHONE'},
        @{Serial=$WearEmulatorSerial;Name='watch';RecordDevice='WEAR'}
    )) {
        $names = Get-RemoteGateFileNames $device.Serial
        foreach ($name in $names) {
            $match = [regex]::Match($name, '^gate-(\d{6})\.json$')
            if (-not $match.Success) { continue }
            $index = [int]$match.Groups[1].Value
            $releaseName = 'release-{0:D6}.json' -f $index
            if ($names -contains $releaseName) { continue }
            try { Send-GateRelease $device.Serial $device.RecordDevice $index | Out-Null } catch { }
        }
    }
}

function Save-DeviceScreenshot {
    param([string]$Serial,[string]$Path)
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = [Diagnostics.ProcessStartInfo]::new()
    $process.StartInfo.FileName = $adbPath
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
    $pngSignature = [byte[]](137,80,78,71,13,10,26,10)
    if ($bytes.Length -lt 24 -or -not [System.Linq.Enumerable]::SequenceEqual([byte[]]$bytes[0..7], $pngSignature) -or
        [System.Text.Encoding]::ASCII.GetString($bytes,12,4) -ne 'IHDR') {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
        throw "Screenshot is not a valid PNG for $Serial."
    }
    return $Path
}

function Save-GateMismatchEvidence {
    param(
        [string]$Serial,
        [string]$Name,
        [int]$Index,
        [string]$Phase,
        [string]$Detail,
        [string]$Xml = '',
        [string[]]$VisibleText = @()
    )
    # Preserve exactly what the device showed when a gated capture could not verify its stage.
    # A failing run must leave a screenshot instead of only a thrown message.
    $captured = [DateTimeOffset]::UtcNow
    $stamp = $captured.ToString('yyyyMMddTHHmmss.fffZ')
    $pngPath = Join-Path $evidence ("{0}-gate{1:D3}-{2}-{3}-MISMATCH.png" -f $stamp, $Index, $Name, $Phase)
    try {
        [void](Save-DeviceScreenshot $Serial $pngPath)
    } catch {
        Write-Warning "Could not retain gated mismatch screenshot for $Name gate $Index`: $($_.Exception.Message)"
        $pngPath = $null
    }
    if (-not [string]::IsNullOrWhiteSpace($Xml)) {
        $Xml | Set-Content -LiteralPath (Join-Path $evidence ("{0}-gate{1:D3}-{2}-{3}-MISMATCH-ui.xml" -f $stamp, $Index, $Name, $Phase)) -Encoding utf8
    }
    "phase=mismatch device=$Name serial=$Serial gate=$Index expected_phase=$Phase captured_utc=$($captured.ToString('o')) screenshot=$pngPath detail=$Detail visible_text=$($VisibleText -join '|')" |
        Add-Content -LiteralPath (Join-Path $evidence 'capture-manifest.txt') -Encoding utf8
    return $pngPath
}

function Save-AbortedGateEvidence {
    # Called before any release/disarm. Disarm deletes the run-scoped gate directory, so every
    # still-published gate (for example a hold whose publication job was cancelled by a phone
    # retry) must be copied out first. The arm token is never read into evidence.
    $lines = [System.Collections.Generic.List[string]]::new()
    $records = [System.Collections.Generic.List[object]]::new()
    $lines.Add("run_id=$RunId")
    $lines.Add("expected_phases=$($expectedGatePhases -join ',')")
    foreach ($device in @(
        @{Serial=$PhoneEmulatorSerial;Name='phone';RecordDevice='PHONE'},
        @{Serial=$WearEmulatorSerial;Name='watch';RecordDevice='WEAR'}
    )) {
        try {
            $active = Read-ActiveGateConfig $device.Serial
            if ($null -ne $active -and [string]$active.runId -ceq $RunId) {
                $phases = @($active.phases | ForEach-Object { [string]$_ }) -join ','
                $lines.Add("active device=$($device.RecordDevice) state=armed phases=$phases expires_at_utc_ms=$([long]$active.expiresAtUtcMs)")
            } else {
                $lines.Add("active device=$($device.RecordDevice) state=absent-or-other-run")
            }
        } catch {
            $lines.Add("active device=$($device.RecordDevice) state=unreadable")
        }
        $names = @(Get-RemoteGateFileNames $device.Serial)
        foreach ($name in $names) {
            $match = [regex]::Match($name, '^gate-(\d{6})\.json$')
            if (-not $match.Success) { continue }
            $index = [int]$match.Groups[1].Value
            $record = $null
            try { $record = Read-GateRecord $device.Serial $name } catch { }
            $release = $null
            if ($names -contains ('release-{0:D6}.json' -f $index)) {
                $release = Read-ReleaseRecord $device.Serial $index
            }
            $phase = if ($null -ne $record) { [string]$record.phase } else { 'unreadable' }
            $transactionId = if ($null -ne $record) { [string]$record.transactionId } else { $null }
            $profile = if ($null -ne $record) { [string]$record.profileName } else { $null }
            $publishedAt = if ($null -ne $record) { [long]$record.publishedAtUtcMs } else { $null }
            $hasRelease = $null -ne $release
            $lines.Add("gate device=$($device.RecordDevice) index=$index phase=$phase transaction_id=$transactionId has_release=$hasRelease")
            $records.Add([pscustomobject]@{
                run_id = $RunId
                device = $device.Name
                record_device = $device.RecordDevice
                index = $index
                phase = $phase
                transaction_id = $transactionId
                profile = $profile
                published_at_utc_ms = $publishedAt
                has_release = $hasRelease
                release_source = if ($null -ne $release) { [string]$release.source } else { $null }
                released_at_utc_ms = if ($null -ne $release) { [long]$release.releasedAtUtcMs } else { $null }
                state = if ($hasRelease) { 'released' } else { 'aborted-without-release' }
            })
        }
    }
    $lines | Set-Content -LiteralPath (Join-Path $evidence 'gate-abort-evidence.txt') -Encoding utf8
    $jsonLines = @($records | ForEach-Object { $_ | ConvertTo-Json -Compress })
    ($jsonLines -join "`n") | Set-Content -LiteralPath (Join-Path $evidence 'aborted-gates.jsonl') -Encoding utf8
}

function Capture-GatedSnapshot {
    param([string]$Serial,[string]$Name,[int]$Index,[string]$Phase)
    # The expected stage text is the user-visible contract of each phase. The gate is held open
    # at the real production publication point, so poll a bounded window for that text before
    # accepting the screenshot; a capture from a different screen must fail, never pass.
    $expectedText = switch ($Phase) {
        'CONNECTING'   { 'Connecting' }
        'TRANSFERRING' { 'Transferring data' }
        'PROCESSING'   { 'Processing data' }
        'COMPLETED'    { 'Sync complete' }
        default        { throw "No expected UI text is defined for gated phase '$Phase'." }
    }
    $textDeadline = [DateTimeOffset]::UtcNow.AddSeconds($GateRenderTimeoutSeconds)
    $xml = ''
    $visibleText = @()
    $matched = $false
    $dumpFailure = $null
    try {
        do {
            Start-Sleep -Milliseconds 250
            $xml = Get-UiHierarchy $Serial
            $dumpFailure = $null
            $visibleText = @([regex]::Matches($xml, '(?:text|content-desc)="([^"]*)"') |
                ForEach-Object { [System.Net.WebUtility]::HtmlDecode($_.Groups[1].Value) })
            $matched = @($visibleText | Where-Object { $_ -cmatch [regex]::Escape($expectedText) }).Count -gt 0
        } while (-not $matched -and [DateTimeOffset]::UtcNow -lt $textDeadline)
    } catch {
        # The phone retry can clear the screen mid-capture, leaving no settled window to dump.
        # Fail now instead of burning the remaining deadline, but retain what was on screen.
        $dumpFailure = $_.Exception.Message
        # Do not present an older hierarchy as the current mismatch screen.
        $xml = ''
    }
    if (-not $matched) {
        $mismatchDetail = if ([string]::IsNullOrWhiteSpace($dumpFailure)) {
            'Expected stage text was never visible.'
        } else {
            "UI hierarchy unavailable: $dumpFailure"
        }
        $mismatchPath = Save-GateMismatchEvidence -Serial $Serial -Name $Name -Index $Index -Phase $Phase `
            -Detail $mismatchDetail -Xml $xml -VisibleText $visibleText
        throw ("Gated $Name gate $Index did not show the real '$Phase' stage. Expected visible text " +
            "containing '$expectedText' but captured '$($visibleText -join '|')'. $mismatchDetail " +
            "Mismatch screenshot: $mismatchPath. The gate fired without the matching production screen being present.")
    }
    $captured = [DateTimeOffset]::UtcNow
    $stamp = $captured.ToString('yyyyMMddTHHmmss.fffZ')
    $path = Join-Path $evidence ("{0}-gate{1:D3}-{2}-{3}.png" -f $stamp, $Index, $Name, $Phase)
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = [Diagnostics.ProcessStartInfo]::new()
    $process.StartInfo.FileName = $adbPath
    $process.StartInfo.Arguments = "-s $Serial exec-out screencap -p"
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    if (-not $process.Start()) { throw "Could not start adb screenshot for $Name gate $Index." }
    $file = [IO.File]::Create($path)
    try { $process.StandardOutput.BaseStream.CopyTo($file) } finally { $file.Dispose() }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        throw "Screenshot failed for $Name gate $Index`: $($process.StandardError.ReadToEnd())"
    }
    $bytes = [IO.File]::ReadAllBytes($path)
    $pngSignature = [byte[]](137,80,78,71,13,10,26,10)
    if ($bytes.Length -lt 24 -or -not [System.Linq.Enumerable]::SequenceEqual([byte[]]$bytes[0..7], $pngSignature) -or
        [System.Text.Encoding]::ASCII.GetString($bytes,12,4) -ne 'IHDR') {
        Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        throw "Gated screenshot is not a valid PNG for $Name gate $Index."
    }
    $xml | Set-Content -LiteralPath (Join-Path $evidence ("{0}-gate{1:D3}-{2}-{3}-ui.xml" -f $stamp, $Index, $Name, $Phase)) -Encoding utf8
    (Invoke-Adb $Serial @('logcat','-d','-v','epoch','-t','200','-s','SyncUiGate:I','SyncUiPhase:D','MultiProfileSyncE2E:D','DataLayerSync:D','*:S')).Output |
        Set-Content -LiteralPath (Join-Path $evidence ("{0}-gate{1:D3}-{2}-{3}-status.log" -f $stamp, $Index, $Name, $Phase)) -Encoding utf8
    $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    return [pscustomobject]@{
        CapturedUtc = $captured
        Path = $path
        Sha256 = $hash
        VisibleText = $visibleText
    }
}

function Invoke-GatedSyncCapture {
    param([int]$TimeoutSeconds = 240,[int]$QuiescenceSeconds = 3)
    $devices = @(
        @{Serial=$PhoneEmulatorSerial;Name='phone';RecordDevice='PHONE'},
        @{Serial=$WearEmulatorSerial;Name='watch';RecordDevice='WEAR'}
    )
    $seen = @{ phone = @{}; watch = @{} }
    $captureStarted = [DateTimeOffset]::UtcNow
    $deadline = $captureStarted.AddSeconds($TimeoutSeconds)
    $lastNewGate = [DateTimeOffset]::UtcNow
    $manifestPath = Join-Path $evidence 'gate-capture-manifest.txt'
    $recordsPath = Join-Path $evidence 'gate-records.jsonl'
    @(
        "run_id=$RunId gate_timeout_ms=$gateTimeoutMillis capture_timeout_s=$TimeoutSeconds quiescence_s=$QuiescenceSeconds",
        'live_timing_claim=false simultaneous_state_claim=false cross_device_phase_match_claim=false paused_run=true'
    ) | Set-Content -LiteralPath $manifestPath -Encoding utf8
    Set-Content -LiteralPath $recordsPath -Value '' -Encoding utf8

    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        $foundNew = $false
        foreach ($device in $devices) {
            $names = Get-RemoteGateFileNames $device.Serial
            foreach ($name in $names) {
                $match = [regex]::Match($name, '^gate-(\d{6})\.json$')
                if (-not $match.Success) { continue }
                $index = [int]$match.Groups[1].Value
                if ($seen[$device.Name].ContainsKey($index)) { continue }
                $record = Read-GateRecord $device.Serial $name
                if ($record.runId -ne $RunId) {
                    throw "Gate record run mismatch on $($device.Name): expected $RunId, got $($record.runId)."
                }
                if ($record.device -ne $device.RecordDevice) {
                    throw "Gate record device mismatch on $($device.Name): expected $($device.RecordDevice), got $($record.device)."
                }
                if ($record.phase -notin $expectedGatePhases) {
                    throw "Gate record has unexpected phase '$($record.phase)' on $($device.Name)."
                }
                if ([string]::IsNullOrWhiteSpace([string]$record.transactionId)) {
                    throw ("Gate record $($device.Name)#$index ($($record.phase)) has no transaction " +
                        'identity; refusing an uncorrelated capture.')
                }
                $snapshot = Capture-GatedSnapshot $device.Serial $device.Name $index $record.phase
                Send-GateRelease $device.Serial $device.RecordDevice $index | Out-Null
                $release = Wait-GateRelease $device.Serial $index 10
                if ($null -eq $release) {
                    throw "Harness release marker never appeared for $($device.Name) gate $index ($($record.phase)); the gate would time out and the capture is invalid."
                }
                if ($release.runId -ne $RunId -or $release.index -ne $index -or $release.device -ne $device.RecordDevice) {
                    throw "Harness release marker identity mismatch for $($device.Name) gate $index."
                }
                if ($release.source -ne 'harness' -or $release.tokenValidated -ne $true) {
                    throw "Gate $($device.Name)#$index was released by '$($release.source)' (tokenValidated=$($release.tokenValidated)) instead of the harness; refusing the capture."
                }
                $line = "gate_event run_id=$RunId device=$($device.Name) index=$index phase=$($record.phase) " +
                    "transaction_id=$($record.transactionId) profile=$($record.profileName) " +
                    "armed_at_utc_ms=$($record.armedAtUtcMs) published_at_utc_ms=$($record.publishedAtUtcMs) " +
                    "published_at_elapsed_realtime_ms=$($record.publishedAtElapsedRealtimeMs) " +
                    "captured_utc=$($snapshot.CapturedUtc.ToString('o')) " +
                    "released_at_utc_ms=$($release.releasedAtUtcMs) released_at_elapsed_realtime_ms=$($release.releasedAtElapsedRealtimeMs) " +
                    "release_source=harness screenshot=$($snapshot.Path) sha256=$($snapshot.Sha256) " +
                    "visible_text=$($snapshot.VisibleText -join '|') live_timing_claim=false simultaneous_state_claim=false"
                $line | Add-Content -LiteralPath $manifestPath -Encoding utf8
                [pscustomobject]@{
                    run_id = $RunId
                    device = $device.Name
                    index = $index
                    phase = $record.phase
                    transaction_id = $record.transactionId
                    profile = $record.profileName
                    armed_at_utc_ms = $record.armedAtUtcMs
                    published_at_utc_ms = $record.publishedAtUtcMs
                    published_at_elapsed_realtime_ms = $record.publishedAtElapsedRealtimeMs
                    captured_utc = $snapshot.CapturedUtc.ToString('o')
                    released_at_utc_ms = $release.releasedAtUtcMs
                    released_at_elapsed_realtime_ms = $release.releasedAtElapsedRealtimeMs
                    release_source = 'harness'
                    screenshot = $snapshot.Path
                    sha256 = $snapshot.Sha256
                    live_timing_claim = $false
                    simultaneous_state_claim = $false
                } | ConvertTo-Json -Compress | Add-Content -LiteralPath $recordsPath -Encoding utf8
                $seen[$device.Name][$index] = [pscustomobject]@{
                    Record = $record
                    Release = $release
                    Snapshot = $snapshot
                }
                $lastNewGate = [DateTimeOffset]::UtcNow
                $foundNew = $true
            }
        }
        if (-not $foundNew) {
            $phoneComplete = @($seen['phone'].Values | Where-Object { $_.Record.phase -eq 'COMPLETED' }).Count -gt 0
            $watchComplete = @($seen['watch'].Values | Where-Object { $_.Record.phase -eq 'COMPLETED' }).Count -gt 0
            if ($phoneComplete -and $watchComplete -and
                ([DateTimeOffset]::UtcNow - $lastNewGate).TotalSeconds -ge $QuiescenceSeconds) {
                break
            }
            Start-Sleep -Milliseconds 250
        }
    }

    $elapsed = [math]::Round(([DateTimeOffset]::UtcNow - $captureStarted).TotalSeconds, 3)
    $coverage = @()
    $missingByDevice = @{}
    foreach ($device in $devices) {
        $entries = @($seen[$device.Name].Values)
        $phases = @($entries | ForEach-Object { $_.Record.phase } | Sort-Object -Unique)
        $missing = @($expectedGatePhases | Where-Object { $phases -notcontains $_ })
        $transactions = @($entries | ForEach-Object { [string]$_.Record.transactionId } |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Sort-Object -Unique)
        $missingByDevice[$device.Name] = $missing
        $coverage += ("device=$($device.Name) gates=$($entries.Count) phases=$($phases -join ',') " +
            "missing_phases=$($missing -join ',') transaction_ids=$($transactions -join ',')")
    }
    @(
        "run_id=$RunId",
        "expected_phases=$($expectedGatePhases -join ',')",
        "capture_elapsed_seconds=$elapsed",
        "capture_deadline_reached=$([DateTimeOffset]::UtcNow -ge $deadline)"
    ) + $coverage | Set-Content -LiteralPath (Join-Path $evidence 'gate-coverage.txt') -Encoding utf8

    if ([DateTimeOffset]::UtcNow -ge $deadline) {
        throw "Gated capture timed out after $TimeoutSeconds seconds without both devices completing; see gate-coverage.txt."
    }
    foreach ($device in $devices) {
        $entries = @($seen[$device.Name].Values)
        if ($entries.Count -eq 0) {
            throw "No real sync-UI publication gate was observed on $($device.Name); the run cannot claim gated screenshots."
        }
        if (@($entries | Where-Object { $_.Record.phase -eq 'COMPLETED' }).Count -eq 0) {
            throw "No COMPLETED sync-UI gate was observed on $($device.Name); the paired run cannot claim completion evidence."
        }
        if ($missingByDevice[$device.Name].Count -gt 0) {
            # Real sync runs may legitimately skip a stage (e.g. phone PROCESSING collapses into
            # TRANSFERRING for a follow-up profile). Report the gap instead of forcing a fake gate.
            Write-Warning ("Gated $($device.Name) capture did not observe these naturally published " +
                "phases: $($missingByDevice[$device.Name] -join ',') " +
                "(expected all of $($expectedGatePhases -join ',')). No gate was synthesized.")
        }
    }
    Write-Host "GATED_CAPTURE_PASS run_id=$RunId phone_gates=$($seen['phone'].Count) watch_gates=$($seen['watch'].Count)"
}

Push-Location $repoRoot
$preflightPassed = $false
$wearReceiptCreated = $false
try {
    if ($PhoneEmulatorSerial -eq $WearEmulatorSerial) { throw 'Phone and Wear serials must be different.' }
    Assert-Emulator $PhoneEmulatorSerial $ExpectedPhoneAvdName $false
    Assert-Emulator $WearEmulatorSerial $ExpectedWearAvdName $true
    $app = 'mobile/build/outputs/apk/debug/mobile-debug.apk'
    $phoneTest = 'mobile/build/outputs/apk/androidTest/debug/mobile-debug-androidTest.apk'
    $wearApp = 'wearos/build/outputs/apk/debug/wearos-debug.apk'
    $wearTest = 'wearos/build/outputs/apk/androidTest/debug/wearos-debug-androidTest.apk'
    if ($ApkDirectory) {
        $app = Join-Path $ApkDirectory 'mobile-debug.apk'
        $phoneTest = Join-Path $ApkDirectory 'mobile-debug-androidTest.apk'
        $wearApp = Join-Path $ApkDirectory 'wearos-debug.apk'
        $wearTest = Join-Path $ApkDirectory 'wearos-debug-androidTest.apk'
    }
    Install-Preserved $PhoneEmulatorSerial $app
    Install-Preserved $PhoneEmulatorSerial $phoneTest
    Install-Preserved $WearEmulatorSerial $wearApp
    Install-Preserved $WearEmulatorSerial $wearTest
    # A UI/instrumentation activity is not kept alive on Wear by launching the
    # launcher. Foreground the real Wear app before production sync begins; this
    # is not an instrumentation command and therefore does not kill its process.
    Invoke-Adb $WearEmulatorSerial @('shell','monkey','-p',$AppPackage,'1') | Out-Null
    Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'assertRunReceiptAbsent' 'wear-receipt-collision-guard'
    Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'assertTestProfilesAbsentBeforeRun' 'phone-collision-guard'
    Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'assertTestProfilesAbsentBeforeProductionSync' 'wear-collision-guard'
    $preflightPassed = $true
    $receiptMs = 'none'
    Capture-Evidence 'before-sync'
    Invoke-Adb $WearEmulatorSerial @('shell','monkey','-p',$AppPackage,'1') | Out-Null
    Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'prepareTwoProfilesForManualSyncVisualCapture' 'phone-profile-setup'
    # Persist the exact existing WorkRequest IDs immediately before the production
    # UI action. The completion assertion then rejects any stale terminal work.
    Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'captureManualSyncWorkBaseline' 'phone-manual-sync-baseline'
    if ($AppPackage -eq 'com.gabstra.myworkoutassistant.syncsafe') {
        # The isolated app has no Health Connect access. Exercise the real production worker
        # directly; this proves data sync, not the obscured UI's visual phases.
        Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'triggerIsolatedManualSyncAndWait' 'phone-isolated-sync'
        Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'rejectIsolatedStaleSnapshot' 'phone-stale-rejected'
        Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'prepareIsolatedCompletionJournal' 'wear-journal-prepare'
        Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'rejectIsolatedMissingCompletion' 'phone-missing-completion-rejected'
        Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'clearIsolatedCompletionJournal' 'wear-journal-verify-clear'
        Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'verifyBothProductionSyncedStoresAndCleanup' 'wear-isolated-verify'
        $wearReceiptCreated = $true
        Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'verifyPersistedReceipt' 'wear-isolated-receipt'
        Remove-OwnedWearReceipt
        Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'cleanupOnlyRunOwnedPhoneProfiles' 'phone-isolated-cleanup'
        $preflightPassed = $false
        Write-Host "DATA_SYNC_PASS run_id=$RunId evidence=$evidence; visual phases not tested"
        return
    }
    # Arm each device at its own production UI publication point with an independent,
    # run-scoped control token and timeout. Arming is instrumentation, so relaunch both
    # real apps afterwards; the file-backed config survives the force-stop.
    Arm-SyncUiGate $PhoneEmulatorSerial $phoneClass 'phone-gate-arm' 'PHONE'
    Arm-SyncUiGate $WearEmulatorSerial $wearClass 'wear-gate-arm' 'WEAR'
    Invoke-Adb $WearEmulatorSerial @('shell','monkey','-p',$AppPackage,'1') | Out-Null
    Invoke-Adb $PhoneEmulatorSerial @('shell','monkey','-p',$AppPackage,'1') | Out-Null
    # Wait until the real foreground app exposes its accessible sync action. A fixed
    # delay is insufficient here: the launcher may still be foreground during startup.
    # The current visual test runs in English; match the actual sync control,
    # not another accessible element such as a tab-navigation arrow.
    $syncAction = Wait-ForUiNode $PhoneEmulatorSerial 'content-desc="(Sync with watch)"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' 45 'Production phone sync action'
    Capture-Evidence 'phone-app-launched'
    # Trigger the same production manual-sync callback from WorkoutsScreen's
    # accessible top-bar action, not a guessed menu entry or coordinate.
    $bounds = $syncAction.Match
    $tapX = [int](([int]$bounds.Groups[2].Value + [int]$bounds.Groups[4].Value) / 2)
    $tapY = [int](([int]$bounds.Groups[3].Value + [int]$bounds.Groups[5].Value) / 2)
    # Instrumentation targets the app package and Android force-stops that package
    # as the test starts. Never run it between the production UI trigger and visual
    # phase capture: doing so kills the very activity whose stages we need to see.
    # Tap first and immediately sample on this PowerShell runspace. A Task.Run
    # script block has no PowerShell runspace and cannot execute the sampler.
    Invoke-Adb $PhoneEmulatorSerial @('shell','input','tap',"$tapX","$tapY") | Out-Null
    # The gate loop observes real per-device publication events, screenshots the paused
    # screen, and releases each gate explicitly. It never assumes matching labels or
    # simultaneous states between phone and Wear.
    Invoke-GatedSyncCapture -TimeoutSeconds $GateCaptureTimeoutSeconds -QuiescenceSeconds $GateQuiescenceSeconds
    # Completion proof is deliberately after all visual observations. Running the
    # instrumentation here may stop the foreground app, but cannot erase evidence.
    Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'waitForManualSyncCompletion' 'phone-manual-sync-verified'
    Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'verifyBothProductionSyncedStoresAndCleanup' 'wear-receipt-verify-cleanup'
    $instrumentationReceiptLog = Get-Content -Raw -LiteralPath (Join-Path $evidence 'wear-receipt-verify-cleanup.instrumentation.log')
    $receiptLog = (Invoke-Adb $WearEmulatorSerial @('logcat','-d','-v','epoch','-s','MultiProfileSyncE2E:I','*:S')).Output -join "`n"
    $receiptLog | Set-Content -LiteralPath (Join-Path $evidence 'wear-receipt-logcat.log') -Encoding utf8
    $correlatedReceiptPattern = "WEAR_RECEIPT run=$([regex]::Escape($RunId)) timestamp_ms=(\d+)"
    if ($instrumentationReceiptLog -match $correlatedReceiptPattern) {
        $receiptMs = $Matches[1]
    } elseif ($receiptLog -match $correlatedReceiptPattern) {
        $receiptMs = $Matches[1]
    } else {
        $receiptMs = $null
    }
    if ($null -eq $receiptMs) {
        throw 'Wear verification returned no correlated receipt; post-sync evidence is invalid.'
    }
    $wearReceiptCreated = $true
    Invoke-Instrumentation $WearEmulatorSerial $AppPackage $wearClass 'verifyPersistedReceipt' 'wear-persisted-receipt'
    $persistedReceiptLog = Get-Content -Raw -LiteralPath (Join-Path $evidence 'wear-persisted-receipt.instrumentation.log')
    $persistedReceiptPattern = "WEAR_PERSISTED_RECEIPT run=$([regex]::Escape($RunId)) timestamp_ms=(\d+)"
    if ($persistedReceiptLog -match $persistedReceiptPattern) {
        $persistedReceiptMs = $Matches[1]
    } else {
        $persistedReceiptLog = (Invoke-Adb $WearEmulatorSerial @('logcat','-d','-v','epoch','-s','MultiProfileSyncE2E:I','*:S')).Output -join "`n"
        $persistedReceiptLog | Set-Content -LiteralPath (Join-Path $evidence 'wear-persisted-receipt-logcat.log') -Encoding utf8
        if ($persistedReceiptLog -match $persistedReceiptPattern) {
            $persistedReceiptMs = $Matches[1]
        } else {
            $persistedReceiptMs = $null
        }
    }
    if ($persistedReceiptMs -ne $receiptMs) {
        throw 'Persisted Wear receipt did not exactly match run and timestamp; refusing receipt-backed evidence label.'
    }
    "verified_wear_receipt_ms=$receiptMs run_id=$RunId" | Set-Content -LiteralPath (Join-Path $evidence 'verified-wear-receipt.txt') -Encoding utf8
    Capture-Evidence 'after-verified-wear-receipt'
    Capture-Evidence 'after-wear-cleanup'
    Remove-OwnedWearReceipt
    Invoke-Instrumentation $PhoneEmulatorSerial $AppPackage $phoneClass 'cleanupOnlyRunOwnedPhoneProfiles' 'phone-cleanup'
    Disarm-SyncUiGate $PhoneEmulatorSerial $phoneClass 'phone-gate-disarm' 'PHONE'
    Disarm-SyncUiGate $WearEmulatorSerial $wearClass 'wear-gate-disarm' 'WEAR'
    Write-Host "PASS run_id=$RunId evidence=$evidence"
} catch {
    $failure = $_
    if ($preflightPassed) {
        # Capture the still-published gate records before release/disarm deletes them.
        try { Save-AbortedGateEvidence } catch { Write-Warning "Could not preserve aborted gate evidence: $($_.Exception.Message)" }
        Release-OutstandingGates
        Disarm-SyncUiGate $PhoneEmulatorSerial $phoneClass 'phone-gate-disarm-on-failure' 'PHONE'
        Disarm-SyncUiGate $WearEmulatorSerial $wearClass 'wear-gate-disarm-on-failure' 'WEAR'
    }
    Remove-OwnedWearReceipt
    if ($preflightPassed) {
        Try-Cleanup $WearEmulatorSerial $AppPackage $wearClass 'cleanupOwnedProfilesAfterFailedPairedRun' 'wear-final-cleanup'
        Try-Cleanup $PhoneEmulatorSerial $AppPackage $phoneClass 'cleanupOnlyRunOwnedPhoneProfiles' 'phone-final-cleanup'
    }
    foreach ($device in @(@{Serial=$PhoneEmulatorSerial;Name='phone'},@{Serial=$WearEmulatorSerial;Name='watch'})) {
        try { (Invoke-Adb $device.Serial @('logcat','-d','-v','epoch')).Output | Set-Content (Join-Path $evidence "$($device.Name)-full-logcat.log") -Encoding utf8 } catch { }
    }
    throw $failure
} finally {
    if ($preflightPassed) {
        # Idempotent fail-safe: no run-scoped gate control survives the harness.
        Disarm-SyncUiGate $PhoneEmulatorSerial $phoneClass 'phone-gate-final-disarm' 'PHONE'
        Disarm-SyncUiGate $WearEmulatorSerial $wearClass 'wear-gate-final-disarm' 'WEAR'
    }
    Pop-Location
}




