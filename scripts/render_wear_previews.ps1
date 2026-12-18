<#
.SYNOPSIS
Renders the real Wear Compose @Preview annotations to PNGs with Roborazzi + Robolectric,
isolating every preview variant or small batch in a separate, killable process.

.DESCRIPTION
Scans the compiled `wearos` main-source-set @Preview annotations (including custom multipreview
annotations and all @PreviewParameter values) and renders each variant at its own declared
device (Watch4 396x396 and Watch7 480x480).

A single Robolectric main looper can hang forever on one preview. An in-process JUnit timeout
cannot recover that, so this runner:
  * asks the shared `WearPreviewRenderTest` scanner for the full variant inventory first,
  * renders small batches via `WearPreviewRenderTest`, each in its own process,
  * enforces a separate inventory deadline plus an external per-batch/per-item timeout,
  * captures bounded jstack thread dumps of the attempt's JVMs before killing them on timeout,
  * re-reads the test-written `render-manifest.jsonl` after every attempt,
  * splits a timed-out batch in half until the offending variant is isolated,
  * appends explicit `timeout` / `process_error` / `missing` manifest records for variants that
    produce no test record, and
  * never deletes a previously successful PNG or record unless `-Clean` is passed.

Batches are packed by preview method (`declaringClass#method`) so a hanging composable is
isolated to its own killable method group; every variant in a timed-out method-only batch is
recorded as an explicit timeout with the shared method identity rather than silently skipped.
Each attempt and the final report record git HEAD, source-tree and compiled-class fingerprints,
the Gradle compile-task state, and whether a capture predates the source-freeze timestamp.
The test itself renders to a temporary file and atomically promotes it on success, so a
timed-out re-render cannot destroy the last good image. All records preserve the full preview
identity (id, declaring class, method, preview name/group, device, parameter).

Each render attempt hands its exact variant ids to the test JVM through a private request file
whose absolute path is passed in the `WEAR_PREVIEW_REQUEST_FILE` environment variable of that one
Gradle process. The file lives under the attempt's run log directory and is removed when the
attempt ends. Because the path is per-run and only reaches the child process that was launched
with it, a concurrent run cannot overwrite or clear another run's ids, and a direct `./gradlew`
invocation (no environment variable) never reads a request file at all, so it cannot consume a
stale filter left behind by a killed run. Using an environment variable instead of
`-PwearPreviewFilter` keeps the Gradle configuration cache reusable across batches.

The same Gradle process also receives a unique `WEAR_PREVIEW_ATTEMPT_TOKEN`; every manifest
record it writes carries that token. The manifest itself is append-only and shared, so a
concurrent attempt rendering the same variant ids can append records inside this attempt's byte
range. Only records tagged with this attempt's token count as its artifacts; a missing or
ambiguous token fails closed instead of certifying another attempt's work.

.PARAMETER Filter
Optional case-insensitive substring matched against the generated preview id. The inventory and
report still use the full scanned set; only the selected variants are attempted.

.PARAMETER GradleUserHome
Optional GRADLE_USER_HOME override. When omitted, a writable environment value is used, or the
repo-local `.sandbox-gradle-home` fallback when the environment value is read-only.

.PARAMETER RobolectricDependencyDir
Optional directory containing Robolectric's android-all-instrumented jar.

.PARAMETER InitScript
Optional Gradle init script. Defaults to the repo-local offline substitution script when present.

.PARAMETER SourceFrozenSince
Optional ISO timestamp used to flag captures made before the current source freeze.

.PARAMETER BatchSize
Maximum number of variants rendered by one process. Default 12.

.PARAMETER ItemTimeoutSeconds
Per-variant timeout budget used to derive a batch timeout. Default 20.

.PARAMETER BatchStartupSeconds
Fixed allowance for Gradle configuration plus Robolectric startup. Default 60.

.PARAMETER InventoryTimeoutSeconds
Separate deadline for the one-time inventory scan. This phase also pays Gradle
configuration and, when sources changed, the Wear Kotlin compilation, so it must not share the
per-batch ceiling. Default 300.

.PARAMETER MaxBatchTimeoutSeconds
Hard ceiling for a single batch attempt. Default 90.

.PARAMETER Rerender
Re-run every selected variant even if a successful artifact already exists. Other variants are
never deleted.

.PARAMETER MethodGroupTimeoutSeconds
Optional cap for an attempt that contains only one preview method (at most 4 variants).
A single-method attempt pays the same fixed Gradle configuration and Robolectric startup cost
as any other batch, so its budget is derived from BatchStartupSeconds + ItemTimeoutSeconds by
default; set a positive value only to force a stricter cap. Default 0 (no separate cap).

.PARAMETER RetryFailed
Retry variants whose last durable record is failed/timeout instead of skipping them on resume.

.PARAMETER Clean
Explicitly remove this runner's previous manifest, attempts, report and PNGs. Off by default so
continuing a run preserves earlier successful artifacts.

.PARAMETER Online
Do not add `--offline` when a sandbox Gradle home is selected.

.PARAMETER InventoryOnly
Write and print the variant inventory, then exit without rendering.

.PARAMETER SkipAggregate
Run the render batches without writing/printing the final aggregate report.
#>
[CmdletBinding()]
param(
    [string]$Filter = "",
    [string]$GradleUserHome = "",
    [string]$RobolectricDependencyDir = "",
    [string]$InitScript = "",
    [string]$SourceFrozenSince = "",
    [int]$BatchSize = 12,
    [int]$ItemTimeoutSeconds = 20,
    [int]$BatchStartupSeconds = 60,
    [int]$InventoryTimeoutSeconds = 300,
    [int]$MaxBatchTimeoutSeconds = 90,
    [int]$MethodGroupTimeoutSeconds = 0,
    [switch]$Rerender,
    [switch]$RetryFailed,
    [switch]$Clean,
    [switch]$Online,
    [switch]$InventoryOnly,
    [switch]$SkipAggregate
)

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "platform_common.ps1")
$hiddenWindow = Get-HiddenWindowParameters
$script:RepoRoot = Split-Path -Parent $PSScriptRoot
$script:ModuleDir = Join-Path $script:RepoRoot "wearos"
$script:Gradlew = Join-Path $script:RepoRoot $(if (Test-WindowsHost) { "gradlew.bat" } else { "gradlew" })
$script:OutputDir = Join-Path $script:ModuleDir "build/outputs/roborazzi/wear-previews"
$script:ManifestPath = Join-Path $script:OutputDir "render-manifest.jsonl"
$script:AttemptsPath = Join-Path $script:OutputDir "render-attempts.jsonl"
$script:ReportPath = Join-Path $script:OutputDir "render-report.json"
$script:InventoryPath = Join-Path $script:OutputDir "wear-preview-scan.json"
$script:RequestEnvVar = "WEAR_PREVIEW_REQUEST_FILE"
# Attempt token carried by every manifest record this attempt's test JVM writes. It must be
# globally unique because two independent runner processes can render the same variant ids at
# the same time; the token is what lets the runner tell its own durable records apart from a
# concurrent attempt's records.
$script:AttemptTokenEnvVar = "WEAR_PREVIEW_ATTEMPT_TOKEN"
$script:RunToken = [Guid]::NewGuid().ToString("N")
$script:RunId = (Get-Date).ToUniversalTime().ToString("yyyyMMdd-HHmmss")
$script:RunLogDir = Join-Path (Join-Path $script:OutputDir "logs") ("$script:RunId-" + [Guid]::NewGuid().ToString("N").Substring(0, 6))
$script:Latest = @{}
$script:Outcomes = @{}
$script:Rerender = [bool]$Rerender
$script:InventoryExitCode = $null
$script:InventoryDaemonAnomaly = $false
$script:InventoryAcceptedFromArtifact = $false
$script:DaemonAnomalyCount = 0

function Test-WritableDirectory {
    param([string]$Path)
    try {
        if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
            New-Item -ItemType Directory -Path $Path -Force -ErrorAction Stop | Out-Null
        }
        $probe = Join-Path $Path (".write-probe-" + [Guid]::NewGuid().ToString("N"))
        [System.IO.File]::WriteAllText($probe, "x")
        Remove-Item -LiteralPath $probe -Force -ErrorAction Stop
        return $true
    }
    catch {
        return $false
    }
}

function Resolve-InputPath {
    param([string]$Path)
    if ([System.IO.Path]::IsPathRooted($Path)) {
        return [System.IO.Path]::GetFullPath($Path)
    }
    return [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $Path))
}
function Resolve-GradleHome {
    $sandbox = Join-Path $script:RepoRoot ".sandbox-gradle-home"
    if ($GradleUserHome) {
        return Resolve-InputPath $GradleUserHome
    }
    $candidate = $env:GRADLE_USER_HOME
    if (-not $candidate) {
        $candidate = Join-Path $HOME ".gradle"
    }
    if (Test-WritableDirectory $candidate) {
        return $candidate
    }
    if (Test-Path -LiteralPath $sandbox -PathType Container) {
        Write-Host "Gradle user home '$candidate' is not writable; using repo-local '$sandbox'." -ForegroundColor Yellow
        return $sandbox
    }
    return $candidate
}

$resolvedGradleHome = Resolve-GradleHome
$env:GRADLE_USER_HOME = $resolvedGradleHome
$sandboxHome = [System.IO.Path]::GetFullPath((Join-Path $script:RepoRoot ".sandbox-gradle-home"))
$usingSandbox = ([System.IO.Path]::GetFullPath($resolvedGradleHome) -eq $sandboxHome)

if (-not $InitScript) {
    $autoInit = Join-Path $sandboxHome "mockk-offline-substitution.init.gradle"
    if (Test-Path -LiteralPath $autoInit -PathType Leaf) {
        $InitScript = $autoInit
    }
}
if (-not $RobolectricDependencyDir) {
    $autoRobolectric = Join-Path $sandboxHome "robolectric-deps"
    if (Test-Path -LiteralPath $autoRobolectric -PathType Container) {
        $RobolectricDependencyDir = $autoRobolectric
    }
}
if ($InitScript) {
    $InitScript = Resolve-InputPath $InitScript
}
if ($RobolectricDependencyDir) {
    $RobolectricDependencyDir = Resolve-InputPath $RobolectricDependencyDir
}

$script:UseOffline = ($usingSandbox -and -not $Online)
$script:ResolvedGradleHome = $resolvedGradleHome
$script:ResolvedInitScript = $InitScript
$script:ResolvedRobolectricDir = $RobolectricDependencyDir

if (-not (Test-Path -LiteralPath $script:Gradlew -PathType Leaf)) {
    throw "Gradle wrapper not found at $script:Gradlew"
}

# Guard every deletion/path below to the module build output directory.
$outputFull = [System.IO.Path]::GetFullPath($script:OutputDir)
$moduleFull = [System.IO.Path]::GetFullPath($script:ModuleDir)
if (-not $outputFull.StartsWith($moduleFull, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to use output directory outside the wearos module: $outputFull"
}
New-Item -ItemType Directory -Path $script:OutputDir -Force | Out-Null
New-Item -ItemType Directory -Path $script:RunLogDir -Force | Out-Null

if ($Clean) {
    foreach ($file in @($script:ManifestPath, $script:AttemptsPath, $script:ReportPath)) {
        if (Test-Path -LiteralPath $file) {
            Remove-Item -LiteralPath $file -Force
        }
    }
    Get-ChildItem -LiteralPath $script:OutputDir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like "*.png" -or $_.Name -like "*.partial-*.png" } |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
    Write-Host "Cleaned previous render artifacts (logs and inventory preserved)." -ForegroundColor Yellow
}

Write-Host "Gradle user home: $script:ResolvedGradleHome"
if ($script:ResolvedInitScript) { Write-Host "Gradle init script: $script:ResolvedInitScript" }
if ($script:ResolvedRobolectricDir) { Write-Host "Robolectric deps: $script:ResolvedRobolectricDir" }
Write-Host ("Offline mode: {0}" -f $(if ($script:UseOffline) { "on" } else { "off" }))

function New-GradleArgs {
    param([string[]]$Extra)
    $list = [System.Collections.Generic.List[string]]::new()
    $list.Add(":wearos:testDebugUnitTest")
    $list.Add("--console=plain")
    $list.Add("--rerun")
    $list.Add("--no-build-cache")
    # Keep this attempt's build inside the job object we own. A shared daemon
    # started by the user (or another invocation) is never ours to kill, and
    # without --no-daemon Gradle would run the build inside such a daemon.
    $list.Add("--no-daemon")
    # Preview-only JVM sizing. The launched single-use Gradle daemon and the forked test JVM
    # both default to an ergonomic initial heap of 1/64 of physical RAM (~1.5 GB on this host).
    # The host runs with no page file, so the Windows commit limit equals physical RAM; when
    # commit is nearly exhausted the test JVM's initial 1606418432-byte commit fails with
    # "The paging file is too small for this operation to complete" (DOS 1455) before any test
    # runs. Lower only the initial commit; max heap capacity and test semantics are unchanged.
    $list.Add("-Dorg.gradle.jvmargs=-Xmx8192m -Xms256m -Dfile.encoding=UTF-8 -XX:+HeapDumpOnOutOfMemoryError -XX:MaxMetaspaceSize=1024m")
    # Tells wearos/build.gradle.kts to give the preview test JVM an explicit 256m initial heap.
    $list.Add("-PwearPreviewRunner=true")
    if ($script:UseOffline) { $list.Add("--offline") }
    if ($script:ResolvedInitScript) {
        $list.Add("--init-script")
        $list.Add($script:ResolvedInitScript)
    }
    if ($script:ResolvedRobolectricDir) {
        $list.Add("-ProbolectricDependencyDir=$script:ResolvedRobolectricDir")
    }
    foreach ($arg in $Extra) { $list.Add($arg) }
    return ,$list.ToArray()
}

function Read-TaskText {
    param($Task)
    try {
        if ($Task.Wait(15000)) {
            return $Task.Result
        }
        return "<timed out capturing process stream>"
    }
    catch {
        return "<error capturing process stream: $($_.Exception.Message)>"
    }
}

# Renderer-owned process isolation.
#
# A render attempt must only ever terminate processes it created. Enumerating
# "all new java/javaw since a pid snapshot" is unsafe: a concurrent user build,
# IDE, or Gradle daemon started while the attempt runs would be killed too.
# Instead the launched Gradle process is assigned to a Windows job object whose
# descendants inherit membership. A daemon reused from another invocation never
# joins that job, and `--no-daemon` keeps this attempt's build inside the owned
# job so a timeout can terminate the whole tree without touching shared state.
function Initialize-RendererJobInterop {
    if (-not (Test-WindowsHost)) { return $false }
    if ("RendererProcessJob" -as [type]) { return $true }
    try {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;

public static class RendererProcessJob
{
    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IO_COUNTERS
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    {
        public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
        public IO_COUNTERS IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct PROCESSENTRY32W
    {
        public uint dwSize;
        public uint cntUsage;
        public uint th32ProcessID;
        public IntPtr th32DefaultHeapID;
        public uint th32ModuleID;
        public uint cntThreads;
        public uint th32ParentProcessID;
        public int pcPriClassBase;
        public uint dwFlags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
        public string szExeFile;
    }

    private const int JobObjectExtendedLimitInformation = 9;
    private const int JobObjectBasicProcessIdList = 3;
    private const uint JobObjectLimitKillOnJobClose = 0x2000;
    private const uint TH32CS_SNAPPROCESS = 0x00000002;

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint processId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool Process32FirstW(IntPtr snapshot, ref PROCESSENTRY32W entry);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool Process32NextW(IntPtr snapshot, ref PROCESSENTRY32W entry);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string lpName);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(IntPtr hJob, int infoClass, IntPtr info, uint length);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateJobObject(IntPtr hJob, uint uExitCode);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool QueryInformationJobObject(IntPtr hJob, int infoClass, IntPtr info, uint length, out uint returnLength);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr hObject);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inherit, int processId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool QueryFullProcessImageNameW(IntPtr process, uint flags, System.Text.StringBuilder name, ref uint size);

    public static string GetImageName(int processId)
    {
        IntPtr handle = OpenProcess(0x1000, false, processId);
        if (handle == IntPtr.Zero) { return string.Empty; }
        try
        {
            var buffer = new System.Text.StringBuilder(1024);
            uint size = 1024;
            if (!QueryFullProcessImageNameW(handle, 0, buffer, ref size)) { return string.Empty; }
            return buffer.ToString();
        }
        finally
        {
            CloseHandle(handle);
        }
    }

    public static IntPtr Create()
    {
        IntPtr job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) { return IntPtr.Zero; }
        var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION();
        info.BasicLimitInformation.LimitFlags = JobObjectLimitKillOnJobClose;
        int size = Marshal.SizeOf(typeof(JOBOBJECT_EXTENDED_LIMIT_INFORMATION));
        IntPtr buffer = Marshal.AllocHGlobal(size);
        try
        {
            Marshal.StructureToPtr(info, buffer, false);
            if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, buffer, (uint)size))
            {
                CloseHandle(job);
                return IntPtr.Zero;
            }
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
        return job;
    }

    public static bool Assign(IntPtr job, IntPtr process)
    {
        return AssignProcessToJobObject(job, process);
    }

    public static bool Terminate(IntPtr job, uint exitCode)
    {
        return TerminateJobObject(job, exitCode);
    }

    public static void Close(IntPtr job)
    {
        if (job != IntPtr.Zero) { CloseHandle(job); }
    }

    // Native parent/child snapshot used only as a fallback when job assignment
    // is unavailable. Descendants are returned breadth-first from rootId.
    public static int[] GetDescendantProcessIds(int rootId)
    {
        var parents = new System.Collections.Generic.Dictionary<int, int>();
        IntPtr snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
        if (snapshot == new IntPtr(-1)) { return new int[0]; }
        try
        {
            var entry = new PROCESSENTRY32W();
            entry.dwSize = (uint)Marshal.SizeOf(typeof(PROCESSENTRY32W));
            if (Process32FirstW(snapshot, ref entry))
            {
                do
                {
                    parents[(int)entry.th32ProcessID] = (int)entry.th32ParentProcessID;
                }
                while (Process32NextW(snapshot, ref entry));
            }
        }
        finally
        {
            CloseHandle(snapshot);
        }

        var children = new System.Collections.Generic.Dictionary<int, System.Collections.Generic.List<int>>();
        foreach (var pair in parents)
        {
            if (!children.ContainsKey(pair.Value))
            {
                children[pair.Value] = new System.Collections.Generic.List<int>();
            }
            children[pair.Value].Add(pair.Key);
        }

        var result = new System.Collections.Generic.List<int>();
        var seen = new System.Collections.Generic.HashSet<int>();
        var queue = new System.Collections.Generic.Queue<int>();
        queue.Enqueue(rootId);
        while (queue.Count > 0)
        {
            int current = queue.Dequeue();
            if (!children.ContainsKey(current)) { continue; }
            foreach (int childId in children[current])
            {
                if (childId == rootId || !seen.Add(childId)) { continue; }
                result.Add(childId);
                queue.Enqueue(childId);
            }
        }
        return result.ToArray();
    }

    public static int[] QueryProcessIds(IntPtr job)
    {
        int bufferSize = 8 + (IntPtr.Size * 512);
        IntPtr buffer = Marshal.AllocHGlobal(bufferSize);
        try
        {
            uint returned;
            if (!QueryInformationJobObject(job, JobObjectBasicProcessIdList, buffer, (uint)bufferSize, out returned))
            {
                return new int[0];
            }
            int count = Marshal.ReadInt32(buffer, 4);
            int[] result = new int[count];
            for (int i = 0; i < count; i++)
            {
                result[i] = Marshal.ReadIntPtr(buffer, 8 + (i * IntPtr.Size)).ToInt32();
            }
            return result;
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }
}
"@
    }
    catch {
        return $false
    }
    return [bool]("RendererProcessJob" -as [type])
}

function New-RendererJob {
    if (-not (Initialize-RendererJobInterop)) { return [IntPtr]::Zero }
    try { return [RendererProcessJob]::Create() }
    catch { return [IntPtr]::Zero }
}

function Close-RendererJob {
    param([IntPtr]$JobHandle = [IntPtr]::Zero)
    if ($JobHandle -eq [IntPtr]::Zero) { return }
    try { [RendererProcessJob]::Close($JobHandle) } catch { }
}

function Add-ProcessToRendererJob {
    param($Process, [IntPtr]$JobHandle = [IntPtr]::Zero)
    if ($JobHandle -eq [IntPtr]::Zero -or $null -eq $Process) { return $false }
    try {
        if ($Process.HasExited) { return $false }
        return [RendererProcessJob]::Assign($JobHandle, $Process.Handle)
    }
    catch { return $false }
}

# Returns only descendants whose parent chain is rooted at the launcher started
# by this attempt. Processes that existed before the attempt are excluded even
# if pid reuse ever made the chain look similar.
function Get-VerifiedDescendantProcessIds {
    param(
        [int]$RootId,
        [int[]]$ExcludeIds = @(),
        [datetime]$NotBefore = [datetime]::MinValue
    )
    if ($RootId -le 0) { return @() }
    if (Test-WindowsHost) {
        if (-not (Initialize-RendererJobInterop)) { return @() }
        try {
            $ids = @([RendererProcessJob]::GetDescendantProcessIds($RootId))
        }
        catch {
            return @()
        }
    }
    else {
        try {
            $ids = @(Get-ProcessDescendantIds -RootProcessId $RootId)
        }
        catch {
            return @()
        }
    }
    $verified = [System.Collections.Generic.List[int]]::new()
    foreach ($id in $ids) {
        if ($ExcludeIds -and $ExcludeIds -contains $id) { continue }
        if ($NotBefore -gt [datetime]::MinValue) {
            $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
            if ($null -eq $proc) { continue }
            try {
                # A process older than this attempt cannot be its descendant; this
                # also defeats parent-pid reuse by an unrelated shared daemon.
                if ($proc.StartTime -lt $NotBefore) { continue }
            }
            catch { continue }
        }
        [void]$verified.Add($id)
    }
    return $verified.ToArray()
}

function Stop-RendererProcesses {
    param(
        $Launcher,
        [IntPtr]$JobHandle = [IntPtr]::Zero,
        [int[]]$PreJavaPids = @()
    )

    $killed = [System.Collections.Generic.List[int]]::new()
    $ownedIds = [System.Collections.Generic.HashSet[int]]::new()
    if ($JobHandle -ne [IntPtr]::Zero) {
        try {
            foreach ($id in [RendererProcessJob]::QueryProcessIds($JobHandle)) { [void]$ownedIds.Add($id) }
        }
        catch { }
    }
    if ($null -ne $Launcher) {
        $launcherStart = [datetime]::MinValue
        try { $launcherStart = $Launcher.StartTime } catch { }
        foreach ($id in @(Get-VerifiedDescendantProcessIds -RootId $Launcher.Id -ExcludeIds $PreJavaPids -NotBefore $launcherStart)) {
            [void]$ownedIds.Add($id)
        }
    }
    $launcherId = if ($null -ne $Launcher) { $Launcher.Id } else { 0 }
    $ownedAliveBefore = @($ownedIds | Where-Object {
        $_ -ne $launcherId -and $null -ne (Get-Process -Id $_ -ErrorAction SilentlyContinue)
    })

    # Terminating the job kills exactly the processes this attempt created. The
    # explicit stop below only covers descendants that slipped into the tree
    # after the job assignment or the verified-tree fallback path.
    if (Test-WindowsHost) {
        if ($JobHandle -ne [IntPtr]::Zero) {
            try { [void][RendererProcessJob]::Terminate($JobHandle, 1) } catch { }
        }
        foreach ($id in $ownedAliveBefore) {
            if ($null -eq (Get-Process -Id $id -ErrorAction SilentlyContinue)) { [void]$killed.Add($id) }
        }

        foreach ($id in @($ownedIds)) {
            if ($id -eq $launcherId) { continue }
            if ($null -eq (Get-Process -Id $id -ErrorAction SilentlyContinue)) { continue }
            try {
                Stop-Process -Id $id -Force -ErrorAction Stop
                [void]$killed.Add($id)
            }
            catch { }
        }

        if ($null -ne $Launcher -and -not $Launcher.HasExited) {
            try {
                Stop-Process -Id $Launcher.Id -Force -ErrorAction Stop
                [void]$killed.Add($Launcher.Id)
            }
            catch { }
        }
        if ($null -ne $Launcher) { [void]$Launcher.WaitForExit(20000) }
    }
    else {
        foreach ($id in @($ownedIds)) {
            if ($id -eq $launcherId) { continue }
            & kill -TERM $id 2>$null
        }
        if ($null -ne $Launcher -and -not $Launcher.HasExited) {
            & kill -TERM $Launcher.Id 2>$null
        }
        Start-Sleep -Milliseconds 500
        foreach ($id in @($ownedIds)) {
            if ($id -eq $launcherId) { continue }
            if ($null -ne (Get-Process -Id $id -ErrorAction SilentlyContinue)) {
                & kill -KILL $id 2>$null
            }
            if ($null -eq (Get-Process -Id $id -ErrorAction SilentlyContinue)) { [void]$killed.Add($id) }
        }
        if ($null -ne $Launcher -and -not $Launcher.HasExited) {
            & kill -KILL $Launcher.Id 2>$null
            [void]$killed.Add($Launcher.Id)
        }
        if ($null -ne $Launcher) { [void]$Launcher.WaitForExit(20000) }
    }

    Start-Sleep -Milliseconds 500

    $remaining = [System.Collections.Generic.HashSet[int]]::new()
    if ($JobHandle -ne [IntPtr]::Zero) {
        try {
            foreach ($id in [RendererProcessJob]::QueryProcessIds($JobHandle)) { [void]$remaining.Add($id) }
        }
        catch { }
    }
    foreach ($id in @($ownedIds)) {
        if ($id -eq $launcherId) { continue }
        if ($null -ne (Get-Process -Id $id -ErrorAction SilentlyContinue)) { [void]$remaining.Add($id) }
    }
    foreach ($id in @($remaining)) {
        if ($null -eq (Get-Process -Id $id -ErrorAction SilentlyContinue)) { continue }
        try {
            Stop-Process -Id $id -Force -ErrorAction Stop
            [void]$killed.Add($id)
        }
        catch { }
    }
    Start-Sleep -Milliseconds 300

    $stillAlive = @()
    if ($JobHandle -ne [IntPtr]::Zero) {
        try {
            foreach ($id in [RendererProcessJob]::QueryProcessIds($JobHandle)) {
                if ($null -ne (Get-Process -Id $id -ErrorAction SilentlyContinue)) { $stillAlive += $id }
            }
        }
        catch { }
    }
    foreach ($id in @($ownedIds)) {
        if ($id -eq $launcherId) { continue }
        if ($null -ne (Get-Process -Id $id -ErrorAction SilentlyContinue)) { $stillAlive += $id }
    }

    return [pscustomobject]@{
        Killed    = @($killed | Sort-Object -Unique)
        Remaining = @($stillAlive | Sort-Object -Unique)
    }
}

function Get-RendererAttemptProcessIds {
    param([IntPtr]$JobHandle = [IntPtr]::Zero, $Launcher = $null)
    $ids = [System.Collections.Generic.HashSet[int]]::new()
    if ($JobHandle -ne [IntPtr]::Zero) {
        try { foreach ($id in [RendererProcessJob]::QueryProcessIds($JobHandle)) { [void]$ids.Add($id) } } catch { }
    }
    if ($null -ne $Launcher) {
        if (Test-WindowsHost) {
            try { foreach ($id in [RendererProcessJob]::GetDescendantProcessIds($Launcher.Id)) { [void]$ids.Add($id) } } catch { }
        }
        else {
            try { foreach ($id in (Get-ProcessDescendantIds -RootProcessId $Launcher.Id)) { [void]$ids.Add($id) } } catch { }
        }
    }
    return @($ids)
}

# Diagnostic only: capture bounded jstack output from the processes this attempt launched,
# before they are terminated. It never waits longer than BudgetSeconds and only inspects the
# job/descendant tree of the launched Gradle client.
function Write-BoundedThreadDumps {
    param(
        [int[]]$ProcessIds = @(),
        [string]$LogBase,
        [int]$BudgetSeconds = 20
    )
    $dumpFiles = [System.Collections.Generic.List[string]]::new()
    if ($ProcessIds.Count -eq 0) { return @() }
    $jstack = $null
    $jstackName = Get-NativeExecutableName -Name "jstack"
    if ($env:JAVA_HOME) {
        $candidate = Join-Path $env:JAVA_HOME (Join-Path "bin" $jstackName)
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $jstack = $candidate }
    }
    if (-not $jstack) {
        $cmd = Get-Command $jstackName -ErrorAction SilentlyContinue
        if ($null -eq $cmd) {
            $notePath = "$LogBase.thread-dumps.txt"
            Set-Content -LiteralPath $notePath -Value "jstack not available; no thread dumps captured." -Encoding UTF8
            return @($notePath)
        }
        $jstack = $cmd.Source
    }
    # jstack only applies to HotSpot JVMs; the job tree also contains cmd.exe/conhost.exe.
    if (Test-WindowsHost) {
        $jvmIds = @($ProcessIds | Where-Object {
            ([RendererProcessJob]::GetImageName($_) -match '(?i)javaw?\.exe$')
        })
    }
    else {
        $jvmIds = @($ProcessIds | Where-Object {
            $proc = Get-Process -Id $_ -ErrorAction SilentlyContinue
            $null -ne $proc -and $proc.ProcessName -match '^java$'
        })
    }
    if ($jvmIds.Count -eq 0) {
        $notePath = "$LogBase.thread-dumps.txt"
        Set-Content -LiteralPath $notePath -Value "No Java processes found in the attempt tree; no thread dumps captured." -Encoding UTF8
        return @($notePath)
    }
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    foreach ($id in ($jvmIds | Select-Object -First 8)) {
        $remaining = $BudgetSeconds - [int]$stopwatch.Elapsed.TotalSeconds
        if ($remaining -le 1) { break }
        $dumpPath = "$LogBase.threads-$id.txt"
        try {
            $dumpProcess = Start-Process -FilePath $jstack -ArgumentList @("-l", "$id") `
                -RedirectStandardOutput $dumpPath -RedirectStandardError "$dumpPath.err" `
                @hiddenWindow -PassThru
            if (-not $dumpProcess.WaitForExit([Math]::Min($remaining, 8) * 1000)) {
                try { Stop-Process -Id $dumpProcess.Id -Force -ErrorAction Stop } catch { }
                [void]$dumpProcess.WaitForExit(2000)
            }
        }
        catch {
            try { Set-Content -LiteralPath $dumpPath -Value "jstack failed: $($_.Exception.Message)" -Encoding UTF8 } catch { }
        }
        $size = 0
        try { $size = (Get-Item -LiteralPath $dumpPath).Length } catch { }
        if ($size -eq 0) {
            $errText = ""
            try { $errText = Get-Content -LiteralPath "$dumpPath.err" -Raw -ErrorAction Stop } catch { }
            try { Set-Content -LiteralPath $dumpPath -Value "jstack produced no output for pid ${id}. $errText" -Encoding UTF8 } catch { }
        }
        if (Test-Path -LiteralPath $dumpPath -PathType Leaf) { [void]$dumpFiles.Add($dumpPath) }
    }
    return $dumpFiles.ToArray()
}

function Invoke-GradleAttempt {
    param(
        [string[]]$GradleArgs,
        [int]$TimeoutSeconds,
        [string]$LogBase,
        [hashtable]$Environment = @{}
    )

    $outLog = "$LogBase.out.log"
    $errLog = "$LogBase.err.log"
    $preJava = @(Get-Process -Name java, javaw -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty Id)

    $psi = [System.Diagnostics.ProcessStartInfo]::new()
    if (Test-WindowsHost) {
        $psi.FileName = $env:ComSpec
        foreach ($arg in @("/d", "/c", $script:Gradlew)) { [void]$psi.ArgumentList.Add($arg) }
    }
    else {
        $setsidCmd = Get-Command setsid -ErrorAction SilentlyContinue
        if ($null -ne $setsidCmd) {
            $psi.FileName = $setsidCmd.Source
            foreach ($arg in @("--wait", $script:Gradlew)) { [void]$psi.ArgumentList.Add($arg) }
        }
        else {
            $psi.FileName = $script:Gradlew
        }
    }
    $psi.WorkingDirectory = $script:RepoRoot
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    # Only the identity supplied for this attempt may reach its Gradle process. Removing the
    # variable first prevents an inherited shell value from silently filtering an unrelated run
    # (for example the inventory step, which renders nothing and must not carry a batch request).
    $requestEnvVar = if ($script:RequestEnvVar) { [string]$script:RequestEnvVar } else { "WEAR_PREVIEW_REQUEST_FILE" }
    [void]$psi.Environment.Remove($requestEnvVar)
    # Same isolation for the attempt token: only the identity explicitly supplied for this
    # attempt may tag its manifest records.
    $attemptTokenEnvVar = if ($script:AttemptTokenEnvVar) { [string]$script:AttemptTokenEnvVar } else { "WEAR_PREVIEW_ATTEMPT_TOKEN" }
    [void]$psi.Environment.Remove($attemptTokenEnvVar)
    foreach ($key in $Environment.Keys) {
        $psi.Environment[[string]$key] = [string]$Environment[$key]
    }
    foreach ($arg in $GradleArgs) { [void]$psi.ArgumentList.Add($arg) }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $psi
    $jobHandle = New-RendererJob
    $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        $null = $process.Start()
        $jobAssigned = Add-ProcessToRendererJob -Process $process -JobHandle $jobHandle
        $outTask = $process.StandardOutput.ReadToEndAsync()
        $errTask = $process.StandardError.ReadToEndAsync()

        $finished = $process.WaitForExit($TimeoutSeconds * 1000)
        $timedOut = -not $finished
        $killed = @()
        $remaining = @()
        $threadDumps = @()
        if ($timedOut) {
            $dumpIds = @(Get-RendererAttemptProcessIds -JobHandle $jobHandle -Launcher $process)
            $threadDumps = @(Write-BoundedThreadDumps -ProcessIds $dumpIds -LogBase $LogBase)
            $killInfo = Stop-RendererProcesses -Launcher $process -JobHandle $jobHandle -PreJavaPids $preJava
            $killed = @($killInfo.Killed)
            $remaining = @($killInfo.Remaining)
        }
        else {
            [void]$process.WaitForExit()
        }
        $stopwatch.Stop()

        $exitCode = $null
        try {
            if ($process.HasExited) { $exitCode = $process.ExitCode }
        }
        catch { }

        $stdout = Read-TaskText $outTask
        $stderr = Read-TaskText $errTask

        # Gradle's client can exit non-zero with "the daemon has disappeared" after printing
        # `BUILD SUCCESSFUL`. The exact cause of the disappearance was not reproduced. The client
        # exit code reflects the transport, so it must keep describing the transport: it is never
        # rewritten to 0 here. This method only flags the anomaly; the caller decides whether a
        # completed artifact from this attempt proves that the step finished. A real failure
        # prints `BUILD FAILED`, so only a non-timeout, unkilled run whose stdout contains
        # Gradle's final `BUILD SUCCESSFUL` line is flagged.
        $originalExitCode = $exitCode
        $daemonAnomaly = $false
        if (-not $timedOut -and $null -ne $exitCode -and $exitCode -ne 0 -and @($killed).Count -eq 0) {
            $daemonGone = ($stderr -match 'daemon has disappeared') -or
                ($stderr -match 'Gradle build daemon disappeared unexpectedly')
            $buildSucceeded = $stdout -match '(?m)^BUILD SUCCESSFUL\b'
            if ($daemonGone -and $buildSucceeded) {
                $daemonAnomaly = $true
                $stdout = $stdout.TrimEnd() + "`r`n" +
                    "[renderer] Gradle printed BUILD SUCCESSFUL but its client exited with code " +
                    "$originalExitCode because the build daemon disappeared. The client exit code is " +
                    "preserved; build completion is only accepted where this attempt's written " +
                    "artifacts prove it. The daemon transport failure is recorded in the err log " +
                    "and render-attempts.jsonl."
                Write-Host ("    WARNING: Gradle daemon disappeared after BUILD SUCCESSFUL; client " +
                    "exit $originalExitCode preserved (not a verified success). See $errLog") -ForegroundColor Yellow
            }
        }

        Set-Content -LiteralPath $outLog -Value $stdout -Encoding UTF8
        Set-Content -LiteralPath $errLog -Value $stderr -Encoding UTF8

        return [pscustomobject]@{
            TimedOut         = $timedOut
            ExitCode         = $exitCode
            OriginalExitCode = $originalExitCode
            DaemonAnomaly    = $daemonAnomaly
            DurationMs       = $stopwatch.ElapsedMilliseconds
            OutLog           = $outLog
            ErrLog           = $errLog
            KilledPids       = $killed
            RemainingPids    = $remaining
            ThreadDumps      = @($threadDumps)
            JobAssigned      = [bool]$jobAssigned
        }
    }
    finally {
        $launcherAlive = $false
        try { $launcherAlive = -not $process.HasExited } catch { }
        if ($launcherAlive) {
            try { Stop-Process -Id $process.Id -Force -ErrorAction Stop } catch { }
            [void]$process.WaitForExit(5000)
        }
        Close-RendererJob -JobHandle $jobHandle
        try { $process.Dispose() } catch { }
    }
}

function Append-JsonLine {
    param([string]$Path, $Record)
    $dir = Split-Path -Parent $Path
    if ($dir) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    ($Record | ConvertTo-Json -Compress -Depth 10) | Add-Content -LiteralPath $Path -Encoding UTF8
}

function Read-ManifestLatest {
    $map = @{}
    if (-not (Test-Path -LiteralPath $script:ManifestPath -PathType Leaf)) {
        return $map
    }
    foreach ($line in [System.IO.File]::ReadLines($script:ManifestPath)) {
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        try {
            $record = $line | ConvertFrom-Json -ErrorAction Stop
        }
        catch {
            continue
        }
        if ($record.id) { $map[[string]$record.id] = $record }
    }
    return $map
}

function Get-ManifestLineCount {
    if (-not (Test-Path -LiteralPath $script:ManifestPath -PathType Leaf)) { return 0 }
    return @([System.IO.File]::ReadAllLines($script:ManifestPath)).Count
}

function Get-ManifestRecordsSince {
    param([int]$Offset, [string]$Path = $script:ManifestPath)
    $records = @()
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $records }
    $lines = [System.IO.File]::ReadAllLines($Path)
    if ($Offset -ge $lines.Count) { return $records }
    $records = @(
        for ($index = $Offset; $index -lt $lines.Count; $index++) {
            $line = $lines[$index]
            if ([string]::IsNullOrWhiteSpace($line)) { continue }
            try {
                $line | ConvertFrom-Json -ErrorAction Stop
            }
            catch {
                continue
            }
        }
    )
    return $records
}

function Get-SafeArtifactName {
    param([string]$Id)
    return ($Id -replace "[^A-Za-z0-9._-]+", "_").Trim("_")
}

function Get-ArtifactRelativePath {
    param([string]$Id)
    return "build/outputs/roborazzi/wear-previews/$(Get-SafeArtifactName $Id).png"
}

function Get-ArtifactFullPath {
    param([string]$Id)
    $relative = (Get-ArtifactRelativePath $Id).Replace("/", "\")
    return Join-Path $script:ModuleDir $relative
}

function Get-ExpectedSizeLabel {
    param([string]$Device)
    $width = [regex]::Match($Device, "width=(\d+)px")
    $height = [regex]::Match($Device, "height=(\d+)px")
    $dpi = [regex]::Match($Device, "dpi=(\d+)")
    if (-not $width.Success -or -not $height.Success) { return $null }
    $dpiValue = if ($dpi.Success) { $dpi.Groups[1].Value } else { "160" }
    return "{0}x{1}px@{2}dpi" -f $width.Groups[1].Value, $height.Groups[1].Value, $dpiValue
}

function Test-ManifestRendered {
    param([string]$Id)
    $record = $script:Latest[$Id]
    if ($null -eq $record -or $record.status -ne "rendered") { return $false }
    $artifact = Get-ArtifactFullPath $Id
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) { return $false }
    return ((Get-Item -LiteralPath $artifact).Length -gt 0)
}

function Test-TerminalOutcome {
    param([string]$Id)
    $record = $script:Latest[$Id]
    if ($null -eq $record) { return $false }
    if ($record.status -eq "rendered") { return (Test-ManifestRendered $Id) }
    # failed / timeout / process_error / missing records are already explicit outcomes.
    return $true
}
function Test-AlreadyDone {
    param([string]$Id)
    if ($script:Outcomes.ContainsKey($Id) -and $script:Outcomes[$Id].status -eq "rendered") {
        return $true
    }
    if ($script:Rerender) { return $false }
    return (Test-ManifestRendered $Id)
}

function New-IdentityFields {
    param($Item)
    return [ordered]@{
        id             = $Item.id
        declaringClass = $Item.declaringClass
        method         = $Item.method
        previewName    = $Item.previewName
        group          = $Item.group
        device         = $Item.device
        deviceTag      = $Item.deviceTag
        parameter      = $Item.parameter
    }
}

function New-OutcomeManifestRecord {
    param(
        $Item,
        [string]$Status,
        [string]$ErrorMessage,
        [string]$AttemptId,
        [string]$AttemptToken,
        $Result
    )
    $record = [ordered]@{}
    $identity = New-IdentityFields $Item
    foreach ($key in $identity.Keys) { $record[$key] = $identity[$key] }
    $record["artifact"] = Get-ArtifactRelativePath $Item.id
    $record["sdk"] = 35
    $record["expectedSizePx"] = Get-ExpectedSizeLabel $Item.device
    $record["status"] = $Status
    $record["capturedAt"] = (Get-Date).ToUniversalTime().ToString("o")
    $record["source"] = "render-orchestrator"
    $record["attemptId"] = $AttemptId
    if (-not [string]::IsNullOrWhiteSpace($AttemptToken)) { $record["attemptToken"] = $AttemptToken }
    if ($null -ne $Result) {
        $record["timedOut"] = [bool]$Result.TimedOut
        $record["exitCode"] = $Result.ExitCode
        if ($Result.DaemonAnomaly) {
            $record["daemonAnomaly"] = $true
            $record["originalExitCode"] = $Result.OriginalExitCode
        }
        $record["durationMs"] = $Result.DurationMs
        $record["outLog"] = $Result.OutLog
        $record["errLog"] = $Result.ErrLog
    }
    if ($ErrorMessage) { $record["error"] = $ErrorMessage }
    return $record
}

function Test-InfrastructureLog {
    param($Result)
    $text = ""
    try { $text += [System.IO.File]::ReadAllText($Result.OutLog) } catch { }
    try { $text += [System.IO.File]::ReadAllText($Result.ErrLog) } catch { }
    return ($text -match "Could not resolve all (files|dependencies)|Could not compile|Compilation error|No tests found for given includes|Could not create service|A problem occurred (configuring|evaluating)")
}

# True only when the file exists and was (re)written after the captured stamp. Used to require
# that the current attempt, not a previous run, produced the artifact being trusted.
function Test-FileRewrittenSince {
    param([string]$Path, $BeforeUtc)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    if ($null -eq $BeforeUtc) { return $true }
    try { $stamp = (Get-Item -LiteralPath $Path).LastWriteTimeUtc } catch { return $false }
    return ($stamp -gt [datetime]$BeforeUtc)
}

# The manifest is shared and append-only, so records from another concurrent attempt can land
# inside this attempt's byte range. Only records that both name a requested id and carry this
# attempt's unique token are evidence for this attempt. A blank token fails closed because it
# cannot distinguish this attempt's records from anyone else's.
function Select-AttemptManifestRecords {
    param([string[]]$RequestedIds, $Records, [string]$AttemptToken)
    if ([string]::IsNullOrWhiteSpace($AttemptToken) -or $null -eq $Records) { return @() }
    return @($Records | Where-Object {
        $null -ne $_ -and
        ([string]$_.attemptToken) -eq $AttemptToken -and
        $RequestedIds -contains ([string]$_.id)
    })
}

# A daemon anomaly is only enough to explain a completed step when every requested variant left
# a durable record tagged with this attempt's token. Otherwise the missing previews stay explicit
# "missing" outcomes; the anomaly never converts them into success.
function Test-BatchArtifactComplete {
    param([string[]]$RequestedIds, $Records, [string]$AttemptToken)
    if ([string]::IsNullOrWhiteSpace($AttemptToken)) { return $false }
    if ($null -eq $Records -or $null -eq $RequestedIds -or $RequestedIds.Count -eq 0) { return $false }
    $attemptRecords = @(Select-AttemptManifestRecords -RequestedIds $RequestedIds -Records $Records -AttemptToken $AttemptToken)
    $recordIds = @($attemptRecords | ForEach-Object { [string]$_.id } | Where-Object { $_ })
    foreach ($id in $RequestedIds) {
        if ($recordIds -notcontains $id) { return $false }
    }
    return $true
}

function New-PreviewRequestFile {
    param([string[]]$Ids, [string]$AttemptId)

    if ($Ids.Count -eq 0) { return $null }
    # One request file per attempt, inside that attempt's own run log directory. Two independent
    # runner processes therefore never share a path, so neither can overwrite or clear the other's
    # ids. The path is handed to exactly one Gradle process through WEAR_PREVIEW_REQUEST_FILE.
    # Passing ids as `-PwearPreviewFilter` would instead add them to the Gradle configuration-cache
    # key and force a full AGP reconfiguration before every batch (measured 50-115s per attempt),
    # which alone can exhaust the batch timeout before a single preview renders.
    $requestPath = Join-Path $script:RunLogDir ("wear-preview-request-$AttemptId.txt")
    $tempPath = "$requestPath.tmp-$PID"
    # Publish atomically: the test JVM must never observe a partially written id list.
    Set-Content -LiteralPath $tempPath -Value ($Ids -join "`n") -Encoding UTF8 -NoNewline
    Move-Item -LiteralPath $tempPath -Destination $requestPath -Force
    return $requestPath
}

function Clear-PreviewRequestFile {
    param([string]$Path)

    if (-not $Path) { return }
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        Remove-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    }
}

function Get-BatchTimeoutSeconds {
    param([int]$Count)
    return [Math]::Min($MaxBatchTimeoutSeconds, $BatchStartupSeconds + ($ItemTimeoutSeconds * $Count))
}

# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Provenance: prove which source tree and compiled classes each attempt used.
# ---------------------------------------------------------------------------
function Get-TreeFingerprint {
    param([string[]]$Roots, [string[]]$Extensions)
    $builder = [System.Text.StringBuilder]::new()
    foreach ($root in $Roots) {
        if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue }
        Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $Extensions -contains $_.Extension.ToLowerInvariant() } |
            Sort-Object FullName |
            ForEach-Object {
                [void]$builder.Append($_.FullName.Substring($script:RepoRoot.Length)).Append('|')
                [void]$builder.Append($_.Length).Append('|')
                [void]$builder.Append($_.LastWriteTimeUtc.Ticks).Append("`n")
            }
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($builder.ToString())
        $hash = $sha.ComputeHash($bytes)
    }
    finally {
        $sha.Dispose()
    }
    return (($hash | ForEach-Object { $_.ToString('x2') }) -join '')
}

function Get-SourceFingerprint {
    return Get-TreeFingerprint -Roots @(
        (Join-Path $script:ModuleDir "src/main/java"),
        (Join-Path $script:ModuleDir "src/main/res")
    ) -Extensions @(".kt", ".java", ".xml")
}

function Get-CompileFingerprint {
    return Get-TreeFingerprint -Roots @(
        (Join-Path $script:ModuleDir "build/intermediates/built_in_kotlinc/debug/compileDebugKotlin"),
        (Join-Path $script:ModuleDir "build/intermediates/built_in_kotlinc/debugUnitTest/compileDebugUnitTestKotlin")
    ) -Extensions @(".class")
}

function Get-LatestSourceWriteTimeUtc {
    $latest = [DateTime]::MinValue
    foreach ($root in @((Join-Path $script:ModuleDir "src/main/java"), (Join-Path $script:ModuleDir "src/main/res"))) {
        if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue }
        Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { @(".kt", ".java", ".xml") -contains $_.Extension.ToLowerInvariant() } |
            ForEach-Object { if ($_.LastWriteTimeUtc -gt $latest) { $latest = $_.LastWriteTimeUtc } }
    }
    return $latest
}

function Get-CompileTaskState {
    param([string]$LogPath)
    if (-not (Test-Path -LiteralPath $LogPath -PathType Leaf)) { return "unknown" }
    $match = Select-String -Path $LogPath -Pattern '^> Task :wearos:compileDebugKotlin\b' -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($null -eq $match) { return "not-run" }
    if ($match.Line -match "UP-TO-DATE") { return "up-to-date" }
    return "executed"
}

function Get-StringHash {
    param([string]$Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($Text))
    }
    finally {
        $sha.Dispose()
    }
    return (($hash | ForEach-Object { $_.ToString('x2') }) -join '')
}

$script:GitHead = ((& git -C $script:RepoRoot rev-parse HEAD 2>$null) -join "").Trim()
$gitStatusLines = @(& git -C $script:RepoRoot status --porcelain 2>$null)
$script:GitDirtyCount = $gitStatusLines.Count
$script:GitStatusHash = Get-StringHash ($gitStatusLines -join "`n")
$script:SourceFingerprintStart = Get-SourceFingerprint
$script:CompileFingerprintStart = Get-CompileFingerprint
if ($SourceFrozenSince) {
    $script:SourceFrozenSinceUtc = [DateTime]::Parse($SourceFrozenSince, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AssumeUniversal).ToUniversalTime()
}
else {
    $script:SourceFrozenSinceUtc = Get-LatestSourceWriteTimeUtc
}
Write-Host ("Source fingerprint: {0}; compile fingerprint: {1}" -f $script:SourceFingerprintStart.Substring(0, 12), $script:CompileFingerprintStart.Substring(0, 12))
Write-Host ("Git: {0} dirty={1}; frozen-since={2:o}" -f $script:GitHead.Substring(0, [Math]::Min(12, $script:GitHead.Length)), $script:GitDirtyCount, $script:SourceFrozenSinceUtc)
# 1. Inventory (shared scanner, no rendering)
# ---------------------------------------------------------------------------
Write-Host ""
# The old fixed request path is obsolete. Remove it so a leftover from a killed older runner
# cannot be mistaken for an active request; nothing in this runner or the test reads it now.
$legacyRequestPath = Join-Path $script:OutputDir "wear-preview-request.txt"
if (Test-Path -LiteralPath $legacyRequestPath -PathType Leaf) {
    Remove-Item -LiteralPath $legacyRequestPath -Force -ErrorAction SilentlyContinue
}
Write-Host "Scanning Wear preview inventory..." -ForegroundColor Cyan
$inventoryArgs = New-GradleArgs -Extra @(
    "--tests", "com.gabstra.myworkoutassistant.preview.WearPreviewInventoryTest"
)
$inventoryStampBefore = $null
if (Test-Path -LiteralPath $script:InventoryPath -PathType Leaf) {
    $inventoryStampBefore = (Get-Item -LiteralPath $script:InventoryPath).LastWriteTimeUtc
}
$inventoryResult = Invoke-GradleAttempt -GradleArgs $inventoryArgs -TimeoutSeconds $InventoryTimeoutSeconds -LogBase (Join-Path $script:RunLogDir "inventory")
if ($inventoryResult.TimedOut) {
    $dumpNote = if ($inventoryResult.ThreadDumps.Count -gt 0) { " Thread dumps: $($inventoryResult.ThreadDumps -join ', ')" } else { "" }
    throw "Inventory scan exceeded ${InventoryTimeoutSeconds}s and was killed.$dumpNote See $($inventoryResult.OutLog)"
}
$inventoryFresh = Test-FileRewrittenSince -Path $script:InventoryPath -BeforeUtc $inventoryStampBefore
$script:InventoryExitCode = $inventoryResult.ExitCode
$script:InventoryDaemonAnomaly = [bool]$inventoryResult.DaemonAnomaly
if ($inventoryResult.DaemonAnomaly) { $script:DaemonAnomalyCount++ }
if ($inventoryResult.ExitCode -ne 0) {
    if ($inventoryResult.DaemonAnomaly -and $inventoryFresh) {
        $script:InventoryAcceptedFromArtifact = $true
        Write-Host (("    WARNING: inventory client exit {0} (daemon anomaly) but this attempt wrote " +
            "a fresh inventory artifact; accepting the scan and recording the anomaly.") -f $inventoryResult.ExitCode) -ForegroundColor Yellow
    }
    else {
        $anomalyNote = if ($inventoryResult.DaemonAnomaly) { " (daemon anomaly but no fresh inventory artifact)" } else { "" }
        throw "Inventory scan failed with exit code $($inventoryResult.ExitCode)$anomalyNote. See $($inventoryResult.OutLog)"
    }
}
if (-not $inventoryFresh) {
    throw "Inventory scan did not write a fresh $script:InventoryPath during this attempt. See $($inventoryResult.OutLog)"
}
$inventory = @(Get-Content -LiteralPath $script:InventoryPath -Raw | ConvertFrom-Json)
if ($inventory.Count -eq 0) {
    throw "Inventory scan produced zero variants."
}
$byId = @{}
foreach ($item in $inventory) { $byId[[string]$item.id] = $item }

$allIds = @($inventory | ForEach-Object { [string]$_.id })
if ($Filter) {
    $selectedIds = @($allIds | Where-Object {
        $_.IndexOf($Filter, [StringComparison]::OrdinalIgnoreCase) -ge 0
    })
}
else {
    $selectedIds = $allIds
}
if ($selectedIds.Count -eq 0) {
    throw "No preview id matched -Filter '$Filter'. Inventory has $($allIds.Count) variants."
}

$script:Latest = Read-ManifestLatest
if ($Rerender) {
    $pending = $selectedIds
}
elseif ($RetryFailed) {
    $pending = @($selectedIds | Where-Object { -not (Test-ManifestRendered $_) })
}
else {
    $pending = @($selectedIds | Where-Object { -not (Test-TerminalOutcome $_) })
}

Write-Host ("Inventory: {0} variants; selected: {1}; already terminal: {2}; pending: {3}" -f `
    $allIds.Count, $selectedIds.Count, ($selectedIds.Count - $pending.Count), $pending.Count) -ForegroundColor Cyan

if ($InventoryOnly) {
    Write-Host "Inventory: $script:InventoryPath"
    exit 0
}

# ---------------------------------------------------------------------------
# 2. Killable batch rendering with durable, append-only receipts
# ---------------------------------------------------------------------------
# When re-rendering, preserve the current PNGs so the previous baseline stays available for
# visual comparison. The renderer then promotes new images atomically over the same path.
if ($Rerender) {
    $baselineDir = Join-Path $script:OutputDir ("baseline/" + $script:RunId)
    $baselineFiles = @()
    foreach ($id in $selectedIds) {
        $source = Get-ArtifactFullPath $id
        if (Test-Path -LiteralPath $source -PathType Leaf) {
            New-Item -ItemType Directory -Path $baselineDir -Force | Out-Null
            $name = "$(Get-SafeArtifactName $id).png"
            Copy-Item -LiteralPath $source -Destination (Join-Path $baselineDir $name) -Force
            $baselineFiles += [ordered]@{ id = $id; file = $name }
        }
    }
    if ($baselineFiles.Count -gt 0) {
        [ordered]@{
            runId     = $script:RunId
            createdAt = (Get-Date).ToUniversalTime().ToString("o")
            files     = $baselineFiles
        } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $baselineDir "baseline-index.json") -Encoding UTF8
        Write-Host "Preserved $($baselineFiles.Count) previous artifact(s) in $baselineDir" -ForegroundColor Yellow
    }
}

$queue = [System.Collections.Generic.Queue[object]]::new()
if ($BatchSize -lt 1) { throw "BatchSize must be >= 1" }
if ($pending.Count -gt 0) {
    # Pack whole preview methods (declaringClass#method) into batches. A Robolectric hang is a
    # property of the composable method, so isolating a method group gives direct evidence for
    # all of its device variants without re-running each sibling through the full timeout.
    $methodGroups = [System.Collections.Generic.List[object]]::new()
    $currentKey = $null
    $currentIds = @()
    foreach ($id in $pending) {
        $item = $byId[$id]
        $key = ([string]$item.declaringClass) + "#" + ([string]$item.method)
        if ($null -eq $currentKey -or $key -eq $currentKey) {
            $currentIds += $id
            $currentKey = $key
        }
        else {
            $methodGroups.Add([pscustomobject]@{ Key = $currentKey; Ids = @($currentIds) })
            $currentIds = @($id)
            $currentKey = $key
        }
    }
    if ($currentIds.Count -gt 0) {
        $methodGroups.Add([pscustomobject]@{ Key = $currentKey; Ids = @($currentIds) })
    }

    $chunkIds = @()
    $chunkKeys = @()
    foreach ($group in $methodGroups) {
        if ($chunkIds.Count -gt 0 -and ($chunkIds.Count + $group.Ids.Count) -gt $BatchSize) {
            $queue.Enqueue([pscustomobject]@{ Ids = @($chunkIds); MethodKeys = @($chunkKeys); Depth = 0 })
            $chunkIds = @()
            $chunkKeys = @()
        }
        $chunkIds += @($group.Ids)
        $chunkKeys += @($group.Key)
    }
    if ($chunkIds.Count -gt 0) {
        $queue.Enqueue([pscustomobject]@{ Ids = @($chunkIds); MethodKeys = @($chunkKeys); Depth = 0 })
    }
}

$attemptSequence = 0
$totalBatches = $queue.Count
while ($queue.Count -gt 0) {
    $job = $queue.Dequeue()
    $ids = @($job.Ids | Where-Object { -not (Test-AlreadyDone $_) })
    if ($ids.Count -eq 0) { continue }

    $attemptSequence++
    $attemptId = "batch-{0:D4}" -f $attemptSequence
    # Run token + attempt id is unique even for two runner processes started in the same second.
    $attemptToken = "$($script:RunToken):$attemptId"
    $idsMethodKeys = @($ids | ForEach-Object {
        ([string]$byId[$_].declaringClass) + "#" + ([string]$byId[$_].method)
    } | Sort-Object -Unique)
    # Every attempt pays the same fixed Gradle configuration + Robolectric startup cost, whether it
    # renders 1 variant or a full batch. Deriving the budget from BatchStartupSeconds keeps that
    # cost out of the per-variant allowance. MethodGroupTimeoutSeconds is only an optional cap.
    $timeoutSeconds = Get-BatchTimeoutSeconds -Count $ids.Count
    if ($MethodGroupTimeoutSeconds -gt 0) {
        $timeoutSeconds = [Math]::Min($timeoutSeconds, $MethodGroupTimeoutSeconds)
    }
    $gradleArgs = New-GradleArgs -Extra @(
        "--tests", "com.gabstra.myworkoutassistant.preview.WearPreviewRenderTest"
    )
    $sourceFingerprint = Get-SourceFingerprint
    $manifestOffset = Get-ManifestLineCount
    $logBase = Join-Path $script:RunLogDir $attemptId

    Write-Host ("[{0}/{1}] {2}: rendering {3} variant(s), timeout {4}s..." -f `
        $attemptSequence, $totalBatches, $attemptId, $ids.Count, $timeoutSeconds)

    $requestPath = New-PreviewRequestFile -Ids $ids -AttemptId $attemptId
    $attemptEnvironment = @{}
    $attemptEnvironment[$script:RequestEnvVar] = $requestPath
    $attemptEnvironment[$script:AttemptTokenEnvVar] = $attemptToken
    try {
        $result = Invoke-GradleAttempt -GradleArgs $gradleArgs -TimeoutSeconds $timeoutSeconds -LogBase $logBase `
            -Environment $attemptEnvironment
    }
    finally {
        Clear-PreviewRequestFile -Path $requestPath
    }
    # The manifest is append-only and shared with concurrent attempts. Keep only records that
    # carry this attempt's token; an unrelated attempt's same-id record must not certify this one.
    $allNewRecords = @(Get-ManifestRecordsSince -Offset $manifestOffset)
    $newRecords = @(Select-AttemptManifestRecords -RequestedIds $ids -Records $allNewRecords -AttemptToken $attemptToken)
    # A daemon anomaly only counts as a completed attempt when every requested variant left a
    # record tagged with this attempt's token. The anomaly never widens acceptance on its own.
    $batchRecordedIds = @($newRecords | ForEach-Object { [string]$_.id } | Where-Object { $_ } | Sort-Object -Unique)
    $batchArtifactsComplete = Test-BatchArtifactComplete -RequestedIds $ids -Records $newRecords -AttemptToken $attemptToken
    $daemonAnomalyVerified = [bool]($result.DaemonAnomaly -and $batchArtifactsComplete)
    $daemonAnomalyMissingIds = if ($result.DaemonAnomaly) { @($ids | Where-Object { $batchRecordedIds -notcontains $_ }) } else { @() }
    if ($result.DaemonAnomaly) { $script:DaemonAnomalyCount++ }
    $compileFingerprint = Get-CompileFingerprint
    $compileTaskState = Get-CompileTaskState $result.OutLog

    $renderedNow = @{}
    $failedNow = @{}
    foreach ($record in $newRecords) {
        $recordId = [string]$record.id
        if (-not $recordId -or $ids -notcontains $recordId) { continue }
        if ($record.status -eq "rendered") { $renderedNow[$recordId] = $record }
        elseif ($record.status -eq "failed") { $failedNow[$recordId] = $record }
    }
    foreach ($id in $ids) {
        if ($renderedNow.ContainsKey($id)) {
            $script:Outcomes[$id] = [pscustomobject]@{ status = "rendered"; attemptId = $attemptId; error = $null }
        }
        elseif ($failedNow.ContainsKey($id)) {
            $script:Outcomes[$id] = [pscustomobject]@{ status = "failed"; attemptId = $attemptId; error = [string]$failedNow[$id].error }
        }
    }

    $remaining = @($ids | Where-Object { -not $script:Outcomes.ContainsKey($_) })

    if (-not $result.TimedOut -and $result.ExitCode -ne 0 -and $newRecords.Count -eq 0 -and (Test-InfrastructureLog $result)) {
        throw "Gradle failed before running any preview (exit $($result.ExitCode)). See $($result.OutLog)"
    }

    $split = $false
    if ($remaining.Count -gt 0) {
        if ($result.TimedOut -or ($result.ExitCode -ne 0 -and -not $result.DaemonAnomaly)) {
            if ($ids.Count -eq 1) {
                $id = $ids[0]
                $status = if ($result.TimedOut) { "timeout" } else { "process_error" }
                $errorMessage = if ($result.TimedOut) {
                    "Render process exceeded ${timeoutSeconds}s and was killed; log: $($result.OutLog)"
                }
                else {
                    "Render process exited with code $($result.ExitCode) without a preview record; log: $($result.OutLog)"
                }
                $script:Outcomes[$id] = [pscustomobject]@{ status = $status; attemptId = $attemptId; error = $errorMessage }
                Append-JsonLine -Path $script:ManifestPath -Record (New-OutcomeManifestRecord -Item $byId[$id] -Status $status -ErrorMessage $errorMessage -AttemptId $attemptId -AttemptToken $attemptToken -Result $result)
            }
            else {
                $remainingByMethod = [ordered]@{}
                foreach ($id in $remaining) {
                    $key = ([string]$byId[$id].declaringClass) + "#" + ([string]$byId[$id].method)
                    if (-not $remainingByMethod.Contains($key)) { $remainingByMethod[$key] = @() }
                    $remainingByMethod[$key] += @($id)
                }
                $remainingKeys = @($remainingByMethod.Keys)
                $jobKeys = @($job.MethodKeys)
                if ($remainingKeys.Count -eq 1 -and $jobKeys.Count -eq 1) {
                    # The batch contained only this preview method: every unresolved variant is
                    # a direct, explicit timeout (no per-sibling re-probe and no hidden success).
                    $status = if ($result.TimedOut) { "timeout" } else { "process_error" }
                    foreach ($id in $remaining) {
                        $errorMessage = if ($result.TimedOut) {
                            "Method-group render process exceeded ${timeoutSeconds}s; method '$($remainingKeys[0])' did not produce this variant; log: $($result.OutLog)"
                        }
                        else {
                            "Method-group render process exited with code $($result.ExitCode); method '$($remainingKeys[0])' did not produce this variant; log: $($result.OutLog)"
                        }
                        $script:Outcomes[$id] = [pscustomobject]@{ status = $status; attemptId = $attemptId; error = $errorMessage }
                        $outRecord = New-OutcomeManifestRecord -Item $byId[$id] -Status $status -ErrorMessage $errorMessage -AttemptId $attemptId -AttemptToken $attemptToken -Result $result
                        $outRecord["scope"] = "method-group"
                        $outRecord["methodKey"] = $remainingKeys[0]
                        $outRecord["independentlyProbed"] = $false
                        Append-JsonLine -Path $script:ManifestPath -Record $outRecord
                    }
                }
                elseif ($remainingKeys.Count -eq 1) {
                    # Isolate the single unresolved preview method before declaring a timeout.
                    $split = $true
                    $queue.Enqueue([pscustomobject]@{ Ids = @($remainingByMethod[$remainingKeys[0]]); MethodKeys = @($remainingKeys[0]); Depth = $job.Depth + 1 })
                    $totalBatches += 1
                }
                else {
                    # We already know this cluster contains a hang; stop bisecting and give each
                    # remaining preview method its own direct terminal attempt. This avoids the
                    # serial full-timeout cost of re-running healthy methods at every tree level.
                    $split = $true
                    foreach ($key in $remainingKeys) {
                        $queue.Enqueue([pscustomobject]@{ Ids = @($remainingByMethod[$key]); MethodKeys = @($key); Depth = $job.Depth + 1 })
                        $totalBatches += 1
                    }
                }
            }
        }
        else {
            foreach ($id in $remaining) {
                $errorMessage = if ($result.DaemonAnomaly) {
                    "Gradle printed BUILD SUCCESSFUL but its client exited with code $($result.ExitCode) after the daemon disappeared and this attempt wrote no manifest record for this preview; log: $($result.OutLog)"
                }
                else {
                    "Gradle succeeded but produced no manifest record for this preview; log: $($result.OutLog)"
                }
                $script:Outcomes[$id] = [pscustomobject]@{ status = "missing"; attemptId = $attemptId; error = $errorMessage }
                Append-JsonLine -Path $script:ManifestPath -Record (New-OutcomeManifestRecord -Item $byId[$id] -Status "missing" -ErrorMessage $errorMessage -AttemptId $attemptId -AttemptToken $attemptToken -Result $result)
            }
        }
    }

    $unresolvedAfter = @($ids | Where-Object {
        -not ($script:Outcomes.ContainsKey($_) -and $script:Outcomes[$_].status -eq "rendered")
    })
    $attemptRecord = [ordered]@{
        runId          = $script:RunId
        attemptId      = $attemptId
        attemptToken   = $attemptToken
        kind           = "render-batch"
        requestedIds   = $ids
        requestedCount = $ids.Count
        requestFile    = $requestPath
        methodKeys     = @($job.MethodKeys)
        timeoutSeconds = $timeoutSeconds
        timedOut       = [bool]$result.TimedOut
        exitCode       = $result.ExitCode
        originalExitCode = $result.OriginalExitCode
        daemonAnomaly  = [bool]$result.DaemonAnomaly
        daemonAnomalyVerified = [bool]$daemonAnomalyVerified
        daemonAnomalyMissingIds = @($daemonAnomalyMissingIds)
        durationMs     = $result.DurationMs
        renderedIds    = @($renderedNow.Keys)
        failedIds      = @($failedNow.Keys)
        unresolvedIds  = $unresolvedAfter
        split          = $split
        killedPids     = @($result.KilledPids)
        remainingPids  = @($result.RemainingPids)
        threadDumps    = @($result.ThreadDumps)
        jobAssigned    = [bool]$result.JobAssigned
        outLog         = $result.OutLog
        errLog         = $result.ErrLog
        capturedAt     = (Get-Date).ToUniversalTime().ToString("o")
        sourceFingerprint  = $sourceFingerprint
        compileFingerprint = $compileFingerprint
        compileTaskState   = $compileTaskState
        gitHead        = $script:GitHead
        gitStatusHash  = $script:GitStatusHash
    }
    Append-JsonLine -Path $script:AttemptsPath -Record $attemptRecord

    $script:Latest = Read-ManifestLatest

    $stateText = if ($result.TimedOut) { "TIMEOUT (killed)" }
        elseif ($result.ExitCode -ne 0 -and $result.DaemonAnomaly) {
            if ($daemonAnomalyVerified) { "exit $($result.ExitCode) (daemon anomaly; artifacts verified)" }
            else { "exit $($result.ExitCode) (daemon anomaly; no artifact evidence)" }
        }
        elseif ($result.ExitCode -ne 0) { "exit $($result.ExitCode)" }
        else { "exit 0" }
    $splitText = if ($split) { ", split" } else { "" }
    Write-Host ("    {0}; rendered {1}, failed {2}, not-rendered {3}{4}" -f `
        $stateText, $renderedNow.Count, $failedNow.Count, $unresolvedAfter.Count, $splitText) `
        -ForegroundColor $(if ($result.TimedOut -or $result.ExitCode -ne 0) { "Yellow" } else { "Gray" })
    if ($result.RemainingPids.Count -gt 0) {
        Write-Host "    WARNING: launched Java processes still alive after kill: $($result.RemainingPids -join ', ')" -ForegroundColor Red
    }
    if ($result.TimedOut -and $result.ThreadDumps.Count -gt 0) {
        Write-Host "    Thread dumps: $($result.ThreadDumps -join ', ')" -ForegroundColor Yellow
    }
}

$script:Latest = Read-ManifestLatest
$script:SourceFingerprintEnd = Get-SourceFingerprint
$script:CompileFingerprintEnd = Get-CompileFingerprint

# ---------------------------------------------------------------------------
# 3. Aggregate report (never omits a selected variant)
# ---------------------------------------------------------------------------
function Get-EffectiveRecord {
    param([string]$Id)
    $item = $byId[$Id]
    $manifestRecord = $script:Latest[$Id]
    $outcome = $script:Outcomes[$Id]
    $artifactPath = Get-ArtifactFullPath $Id
    $artifactExists = (Test-Path -LiteralPath $artifactPath -PathType Leaf) -and ((Get-Item -LiteralPath $artifactPath).Length -gt 0)

    $status = "not_rendered"
    $errorMessage = $null
    $attemptId = $null
    if ($null -ne $outcome) {
        $status = $outcome.status
        $errorMessage = $outcome.error
        $attemptId = $outcome.attemptId
    }
    elseif ($null -ne $manifestRecord) {
        $status = [string]$manifestRecord.status
        if ($manifestRecord.PSObject.Properties.Name -contains "error") { $errorMessage = [string]$manifestRecord.error }
    }

    if ($status -eq "rendered" -and -not $artifactExists) {
        $status = "missing_artifact"
        if (-not $errorMessage) { $errorMessage = "Manifest says rendered but the PNG is missing or empty." }
    }

    $identity = New-IdentityFields $item
    $record = [ordered]@{}
    foreach ($key in $identity.Keys) { $record[$key] = $identity[$key] }
    $record["artifact"] = Get-ArtifactRelativePath $Id
    $record["artifactExists"] = $artifactExists
    $record["sdk"] = 35
    $record["expectedSizePx"] = Get-ExpectedSizeLabel $item.device
    $record["status"] = $status
    $record["attemptId"] = $attemptId
    $record["error"] = $errorMessage
    if ($null -ne $manifestRecord) {
        foreach ($field in @("actualSizePx", "durationMs", "capturedAt", "jvmPid", "artifactBytes", "source", "scope", "methodKey", "independentlyProbed", "timedOut", "exitCode", "attemptId")) {
            if ($manifestRecord.PSObject.Properties.Name -contains $field) {
                $record[$field] = $manifestRecord.$field
            }
        }
    }
    $capturedUtc = $null
    $capturedUtc = $null
    if ($record.Contains("capturedAt") -and $record["capturedAt"]) {
        try {
            $capturedValue = $record["capturedAt"]
            if ($capturedValue -is [DateTime]) {
                $capturedUtc = $capturedValue.ToUniversalTime()
            }
            else {
                $capturedUtc = [DateTime]::Parse(
                    [string]$capturedValue,
                    [Globalization.CultureInfo]::InvariantCulture,
                    [Globalization.DateTimeStyles]::RoundtripKind
                ).ToUniversalTime()
            }
        }
        catch { }
    }
    $record["capturedBeforeSourceFrozen"] = [bool]($null -ne $capturedUtc -and $capturedUtc -lt $script:SourceFrozenSinceUtc)
    return $record
}

$effectiveRecords = @($selectedIds | ForEach-Object { Get-EffectiveRecord $_ })
$rendered = @($effectiveRecords | Where-Object { $_.status -eq "rendered" })
$failed = @($effectiveRecords | Where-Object { $_.status -ne "rendered" })
$stale = @($rendered | Where-Object { $_.capturedBeforeSourceFrozen })

$byDevice = [ordered]@{}
foreach ($record in $effectiveRecords) {
    $tag = [string]$record["deviceTag"]
    if (-not $byDevice.Contains($tag)) {
        $byDevice[$tag] = [ordered]@{ total = 0; rendered = 0; failed = 0 }
    }
    $entry = $byDevice[$tag]
    $entry["total"] = $entry["total"] + 1
    if ($record["status"] -eq "rendered") { $entry["rendered"] = $entry["rendered"] + 1 }
    else { $entry["failed"] = $entry["failed"] + 1 }
}

$statusCounts = [ordered]@{}
foreach ($record in $effectiveRecords) {
    $status = [string]$record["status"]
    if (-not $statusCounts.Contains($status)) { $statusCounts[$status] = 0 }
    $statusCounts[$status] = $statusCounts[$status] + 1
}

if (-not $SkipAggregate) {
    $report = [ordered]@{
        generatedAt    = (Get-Date).ToUniversalTime().ToString("o")
        runId          = $script:RunId
        filter         = $Filter
        inventoryTimeoutSeconds = $InventoryTimeoutSeconds
        daemonAnomalyCount = $script:DaemonAnomalyCount
        inventory      = [ordered]@{
            exitCode                = $script:InventoryExitCode
            daemonAnomaly           = [bool]$script:InventoryDaemonAnomaly
            acceptedFromArtifact    = [bool]$script:InventoryAcceptedFromArtifact
        }
        provenance     = [ordered]@{
            gitHead                 = $script:GitHead
            gitDirtyCount           = $script:GitDirtyCount
            gitStatusHash           = $script:GitStatusHash
            sourceFingerprintStart  = $script:SourceFingerprintStart
            sourceFingerprintEnd    = $script:SourceFingerprintEnd
            sourceChangedDuringRun  = ($script:SourceFingerprintStart -ne $script:SourceFingerprintEnd)
            compileFingerprintStart = $script:CompileFingerprintStart
            compileFingerprintEnd   = $script:CompileFingerprintEnd
            sourceFrozenSinceUtc    = $script:SourceFrozenSinceUtc.ToString("o")
        }
        artifactsDir   = $script:OutputDir
        inventoryFile  = $script:InventoryPath
        manifestFile   = $script:ManifestPath
        attemptsFile   = $script:AttemptsPath
        logsDir        = $script:RunLogDir
        inventoryCount = $allIds.Count
        selectedCount  = $selectedIds.Count
        totalVariants  = $effectiveRecords.Count
        rendered       = $rendered.Count
        failed         = $failed.Count
        staleRendered  = $stale.Count
        statusCounts   = $statusCounts
        byDevice       = $byDevice
        failures       = @($failed | ForEach-Object {
            [ordered]@{
                id     = $_["id"]
                method = $_["method"]
                device = $_["device"]
                status = $_["status"]
                error  = $_["error"]
            }
        })
        records        = $effectiveRecords
    }
    $report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $script:ReportPath -Encoding UTF8

    Write-Host ""
    Write-Host ("Rendered: {0}   Other: {1}   Stale: {2}   Total: {3}" -f $rendered.Count, $failed.Count, $stale.Count, $effectiveRecords.Count) `
        -ForegroundColor $(if ($failed.Count -eq 0) { "Green" } else { "Yellow" })
    foreach ($device in $byDevice.Keys) {
        $entry = $byDevice[$device]
        Write-Host ("  {0}: {1}/{2} rendered, {3} other" -f $device, $entry.rendered, $entry.total, $entry.failed)
    }
    if ($failed.Count -gt 0) {
        Write-Host ""
        Write-Host "Non-rendered variants:" -ForegroundColor Red
        $failed | Select-Object -First 40 | ForEach-Object {
            Write-Host ("  - [{0}] {1}: {2}" -f $_.status, $_.id, $_.error) -ForegroundColor Red
        }
        if ($failed.Count -gt 40) {
            Write-Host ("  ... and {0} more (see report)" -f ($failed.Count - 40)) -ForegroundColor Red
        }
    }
    Write-Host ""
    Write-Host "Artifacts: $script:OutputDir"
    Write-Host "Report:    $script:ReportPath"
    Write-Host "Attempts:  $script:AttemptsPath"
}

if ($script:DaemonAnomalyCount -gt 0) {
    Write-Host ""
    Write-Host (("WARNING: {0} Gradle attempt(s) reported a daemon anomaly (client exit preserved). " +
        "See render-attempts.jsonl for verified/missing artifact evidence.") -f $script:DaemonAnomalyCount) -ForegroundColor Yellow
}
if ($failed.Count -eq 0 -and $stale.Count -eq 0) { exit 0 }
exit 1






















