# Host-platform helpers shared by the launcher scripts (dot-source, do not run).

function Test-WindowsHost {
    return [System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT
}

function Get-HiddenWindowParameters {
    # Splat into Start-Process: -WindowStyle exists only on Windows PowerShell hosts.
    if (Test-WindowsHost) { return @{ WindowStyle = 'Hidden' } }
    return @{}
}

function Get-NativeExecutableName {
    param([Parameter(Mandatory)][string]$Name)

    if (Test-WindowsHost) { return "$Name.exe" }
    return $Name
}

function Get-ProcessDescendantIds {
    param([Parameter(Mandatory)][int]$RootProcessId)

    $pairs = @(& ps -eo 'pid=,ppid=' 2>$null | ForEach-Object {
        $fields = ($_.Trim() -split '\s+')
        if ($fields.Count -eq 2) { [pscustomobject]@{ Id = [int]$fields[0]; Parent = [int]$fields[1] } }
    })
    $found = [System.Collections.Generic.List[int]]::new()
    $pending = [System.Collections.Generic.Queue[int]]::new()
    $pending.Enqueue($RootProcessId)
    while ($pending.Count -gt 0) {
        $current = $pending.Dequeue()
        foreach ($child in ($pairs | Where-Object { $_.Parent -eq $current })) {
            $found.Add($child.Id)
            $pending.Enqueue($child.Id)
        }
    }
    return @($found)
}

function Stop-ProcessTreeById {
    # Force-stops a process and its descendants; returns $true when the root is gone.
    param(
        [Parameter(Mandatory)][int]$ProcessId,
        [int]$TimeoutMilliseconds = 5000
    )

    if (Test-WindowsHost) {
        $taskkillPath = Join-Path ([Environment]::SystemDirectory) "taskkill.exe"
        $hiddenWindow = Get-HiddenWindowParameters
        $terminator = Start-Process -FilePath $taskkillPath `
            -ArgumentList @("/PID", [string]$ProcessId, "/T", "/F") `
            -PassThru -ErrorAction Stop @hiddenWindow
        try {
            return $terminator.WaitForExit($TimeoutMilliseconds) -and $terminator.ExitCode -eq 0
        } finally {
            if (-not $terminator.HasExited) { try { $terminator.Kill() } catch {} }
            $terminator.Dispose()
        }
    }

    $descendants = Get-ProcessDescendantIds -RootProcessId $ProcessId
    foreach ($id in (@($descendants) + @($ProcessId))) {
        & kill -KILL $id 2>$null
    }
    $deadline = [DateTime]::UtcNow.AddMilliseconds($TimeoutMilliseconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { return $true }
        Start-Sleep -Milliseconds 50
    }
    return -not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)
}
