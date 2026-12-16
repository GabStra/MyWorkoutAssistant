# Compare applied Compose samples rather than worker or transport timestamps.
# Each offset is estimated from the shortest adb clock round trip, not exact frame time.
param(
    [Parameter(Mandatory)][string]$Logs,
    [Parameter(Mandatory)][string]$Phone,
    [Parameter(Mandatory)][string]$Watch
)
$ErrorActionPreference = 'Stop'
function Read-SyncTimeline([string]$Serial) {
    $clock = Import-Csv "$Logs/clocks.csv" -Header serial,before,device,after |
        Where-Object serial -eq $Serial |
        Sort-Object { [long]$_.after - [long]$_.before } | Select-Object -First 1
    if (!$clock) { throw "No clock sample for $Serial" }
    $offset = [long]$clock.device - ([long]$clock.before + [long]$clock.after) / 2
    $timeline = [ordered]@{}
    $steps = @()
    $previous = ''
    $profile = 0
    foreach ($line in (Get-Content "$Logs/$Serial.log")) {
        if ($line -notmatch '^(\d\d-\d\d \d\d:\d\d:\d\d\.\d+) .* D SyncFrame:\s+(\w+)\s*(\S*)') { continue }
        $stamp, $phase, $fraction = $Matches[1], $Matches[2], $Matches[3]
        $time = [datetime]::ParseExact($stamp,'MM-dd HH:mm:ss.fff',[cultureinfo]::InvariantCulture)
        $ms = [math]::Round($time.TimeOfDay.TotalMilliseconds - $offset)
        if ($phase -ne $previous) {
            if ($phase -eq 'CONNECTING') { $profile++ }
            $steps += $phase
            $timeline["$profile/$phase"] = $ms
            $previous = $phase
            $next = 5
            $last = 0
        }
        if ($phase -ne 'TRANSFERRING') { continue }
        $percent = [double]::Parse($fraction,[cultureinfo]::InvariantCulture) * 100
        if ($percent + 0.001 -lt $last) { throw "$Serial ring regressed on profile $profile" }
        $last = $percent
        while ($next -le 100 -and $percent + 0.001 -ge $next) {
            $timeline["$profile/$next%"] = $ms
            $next += 5
        }
    }
    $expected = 'CONNECTING TRANSFERRING PROCESSING CONNECTING TRANSFERRING PROCESSING COMPLETED DISMISSED'
    if (($steps -join ' ') -ne $expected) { throw "Unexpected phases on ${Serial}: $steps" }
    foreach ($index in 1,2) {
        if (!$timeline.Contains("$index/100%") -or $timeline["$index/100%"] -eq $timeline["$index/5%"]) {
            throw "$Serial missing intermediate progress or 100% on profile $index"
        }
    }
    return $timeline
}
$mobile = Read-SyncTimeline $Phone
$wear = Read-SyncTimeline $Watch
$rows = foreach ($key in $mobile.Keys) {
    $delta = $wear[$key] - $mobile[$key]
    # Normalize a midnight boundary between the two clock samples.
    if ([math]::Abs($delta) -gt 43200000) { $delta -= [math]::Sign($delta) * 86400000 }
    [pscustomobject]@{ Milestone=$key; WearMinusPhoneMs=$delta; AbsoluteMs=[math]::Abs($delta) }
}
$rows | Export-Csv "$Logs/timing.csv" -NoTypeInformation
$rows | Where-Object Milestone -NotLike '*%' | Format-Table

$gaps = @($rows | Where-Object Milestone -Like '*%' | ForEach-Object AbsoluteMs | Sort-Object)
$mid = [int]($gaps.Count / 2)
$median = ($gaps[$mid-1] + $gaps[$mid]) / 2
Write-Host "Progress: $($gaps.Count) checkpoints, median ${median}ms, maximum $($gaps[-1])ms"
