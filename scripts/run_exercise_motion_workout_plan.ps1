[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true, ParameterSetName = "WorkoutPlan")]
    [string]$WorkoutPlanJson,

    [string]$EquipmentJson,
    [string]$WorkspaceRoot = "build/exercise_motion/workout-plan",
    [string]$ApprovedExerciseDefinitionsJson,
    [string]$SourceReferenceMappingJson,
    [string]$InvocationRunId = "",
    [string]$LibraryRunId = "",
    [string]$InputIdentitySha256 = "",
    [string]$MobilePackageOutputJson = "",
    [string]$IncrementalMobilePackageOutputJson = "",
    [ValidateSet("quality", "fast", "max")]
    [string]$SpeedProfile = "fast",
    [string[]]$OnlyExerciseSlug = @(),
    [string[]]$OnlyExerciseId = @(),
    [string[]]$OnlyExerciseName = @(),
    [string[]]$ExcludeCandidatesFromWorkspaceRoot = @(),
    [string[]]$ExcludeYoutubeCandidatesJson = @(),
    [string[]]$ExcludeYoutubeVideoId = @(),
    [string[]]$ExcludeYoutubeUrl = @(),
    # Fixed-source mode: a manifest of per-exercise prepared candidates JSON
    # (schemaVersion 1, kind "prepared_exercise_candidates") that bypasses
    # discovery and source-download stages entirely.
    [string]$PreparedCandidatesManifest,
    [string]$BodyModelRoot,
    [string]$YouTubePreviewCacheDir,
    [string]$YouTubeSourceCacheDir,
    [string]$SourceOutcomeIndexJson = "build/exercise_motion/source_outcome_index.json",
    [string]$PythonCommand = "",
    [int]$ResultsPerQuery = 100,
    [double]$YouTubeSearchTimeoutSeconds = 60.0,
    [int]$MaxCandidates = 12,
    [int]$CandidateReviewBatchSize = 12,
    # Bake one qualified source first; discovery retries only after that bake fails.
    [int]$CandidateReviewTargetSuitableCount = 1,
    [Nullable[int]]$MaxCandidateReviewTargetSuitableCount = $null,
    [switch]$UseLlamaCppQueryPlanner,
    [switch]$SkipLlamaCppQueryPlanner,
    [switch]$UseDeepSeekQueryPlanner,
    [string]$DeepSeekApiKey,
    [string]$DeepSeekBaseUrl = $(if ($env:LLM_BASE_URL) { $env:LLM_BASE_URL } else { "https://opencode.ai/zen/go/v1" }),
    [string]$DeepSeekModel = $(if ($env:LLM_MODEL) { $env:LLM_MODEL } else { "deepseek-v4.1-flash" }),
    [int]$DeepSeekMaxQueries = 4,
    [int]$VisionCandidatesPerExercise = 12,
    [int]$VisionFramesPerCandidate = 0,
    [int]$VisionMaxChunksPerCandidate = 0,
    [int]$VisionDownloadWorkers = 8,
    [int]$VisionLlmWorkers = 4,
    [switch]$NoExerciseNameRewrite,
    [switch]$NoExerciseMotionContract,
    [switch]$SkipExerciseMotionContractPrefetch,
    [switch]$SkipVisionRanking,
    [switch]$SemanticGateWithLlamaCpp,
    [switch]$SkipSemanticGate,
    [Nullable[int]]$SemanticGateCandidatesPerExercise = 24,
    [Nullable[int]]$SemanticGateMaxCandidatesPerExercise = 24,
    [double]$SemanticGateMinScore = 0.55,
    [Nullable[int]]$SemanticGateLlmWorkers = 4,
    [switch]$PosePrefilter,
    [switch]$SkipPosePrefilter,
    [string]$PosePrefilterModel = "yolo26x-pose.pt",
    [Nullable[int]]$PosePrefilterCandidatesPerExercise = 12,
    [double]$PosePrefilterSampleFps = 8.0,
    [double]$PosePrefilterMaxSeconds = 32.0,
    [ValidateSet("prefix", "spread", "full")]
    [string]$PosePrefilterScanStrategy = "spread",
    [double]$PosePrefilterWindowSeconds = 8.0,
    [double]$PosePrefilterOverlapSeconds = 4.0,
    [double]$PosePrefilterMinScore = 0.45,
    [int]$PosePrefilterWorkers = 1,
    [string]$PosePrefilterDevice = "cuda",
    [int]$PosePrefilterBatchSize = 16,
    [int]$ExerciseWorkers = 1,
    [Nullable[int]]$DiscoveryWorkers,
    [Nullable[int]]$BakeWorkers,
    [ValidateRange(1, 86400)]
    [int]$OutputTimeoutSeconds = 600,
    [int]$StagedWaveSize = 0,
    [ValidateRange(1, 86400)]
    # Retained for wrapper compatibility; ready work is dispatched as soon as it arrives.
    [int]$StagedWaveMaxWaitSeconds = 300,
    # Explicit caps constrain all staged requests. Automatic verified split
    # placement may refill source slots as requests reach final validation.
    [ValidateRange(1, 8)]
    [int]$MaxConcurrentStagedWaves = 1,
    [ValidateRange(0, 100000)]
    [int]$DiscoveryCandidateBudget = 48,
    [ValidateRange(0, 86400)]
    [int]$DiscoveryTimeBudgetSeconds = 180,
    [switch]$CpuPrefetchDuringBake,
    [int]$PrefetchWorkers = 4,
    [int]$PrefetchQueueDepth = 40,
    [ValidateRange(1, 1024)]
    [int]$SourceDownloadWorkers = 2,
    [int]$SourceDownloadCandidates = 3,
    [ValidateSet("auto", "allow", "avoid")]
    [string]$GpuDiscoveryBakeOverlap = "auto",
    [int]$FallbackCandidates = 12,
    [int]$MaxSourceWindowAttempts = 4,
    [int]$MaxFinalOutputRejections = 0,
    [int]$MaxReconstructionCandidateAttempts = 2,
    [double]$SourceReviewTimeoutSeconds = 240.0,
    [double]$FinalReviewTimeoutSeconds = 120.0,
    [double]$CandidateTimeoutSeconds = 0.0,
    [double]$ExerciseTimeoutSeconds = 0.0,
    [int]$MaxSelectedResults = 1,
    [int]$CandidateWorkers = 1,
    [Alias("Resume")]
    [switch]$ReuseExistingSelected,
    [switch]$RetainedSelectionsOnly,
    [switch]$DisableStageResume,
    [switch]$DisableMotionProcessingResume,
    [switch]$AllowDirtyWorktree,
    [switch]$DeferAfterFirstAttempt,
    [switch]$IncludeDisabled,
    [switch]$RequireReconstructionCache,
    [string]$ReconstructionDockerImage = "myworkoutassistant/gvhmr:torch2.3-cu121",
    [switch]$FastProfile,
    [string]$ReconstructionDockerGpus = "all",
    [string]$ReconstructionDockerShmSize = "16g",
    [bool]$WarmGvhmrWorker = $false,
    [switch]$SkipWarmGvhmrWorker,
    [switch]$GvhmrStageSplit,
    [string]$GvhmrWorkerSessionDir,
    [double]$GvhmrWorkerStartupTimeoutSeconds = 600.0,
    [double]$GvhmrWorkerJobTimeoutSeconds = 1200.0,
    [double]$ReconstructionTimeoutSeconds = 1200.0,
    [switch]$SkipMotionTuning,
    [switch]$SkipSourceSegmentDetection,
    [string]$SegmentBaseUrl,
    [string]$SegmentModel,
    [Nullable[double]]$SegmentWindowSeconds,
    [Nullable[double]]$SegmentOverlapSeconds,
    [Nullable[int]]$SegmentFramesPerWindow,
    [double]$SegmentConfidenceThreshold = 0.45,
    [double]$SegmentPaddingSeconds = 0.35,
    [double]$SegmentEndPaddingSeconds = 0.35,
    [Nullable[double]]$SegmentMinSeconds,
    [double]$SegmentMaxSeconds = 0.0,
    [switch]$SkipPreReconstructionSourceValidation,
    [int]$SegmentClassificationWorkers = 4,
    [switch]$RankPreviewVariants,
    [switch]$AdaptivePreviewSettings,
    [switch]$SkipAdaptivePreviewSettings,
    [int]$MaxAdaptivePreviewSettings = 2,
    [switch]$SkipPreviewVariantRanking,
    [switch]$ClassifySupportDominance,
    [switch]$SkipSupportDominanceClassification,
    [int]$ReviewFrames = 6,
    [int]$ReviewLlmWorkers = 4,
    [int]$MaxReviewWindows = 0,
    [double]$MinSelectedScore = 0.55,
    [bool]$FinalOutputValidation = $true,
    [switch]$SkipFinalOutputValidation,
    [switch]$TwoScaleSourceValidation,
    [switch]$SkipTwoScaleSourceValidation,
    [double]$FinalOutputValidationMinScore = 0.90,
    [switch]$ComparativeSegmentSelection,
    [string]$LlamaCppBaseUrl = $(if ($IsLinux) { "http://127.0.0.1:18761" } else { "http://127.0.0.1:8090" }),
    [string]$LlamaCppModel = $(if ($env:EXERCISE_MOTION_LLAMA_CPP_MODEL) { $env:EXERCISE_MOTION_LLAMA_CPP_MODEL } elseif ($IsLinux -and (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen4-35B-A3B-UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf") -PathType Leaf)) { Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen4-35B-A3B-UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf" } else { Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen3.5-9B-Q6_K/Qwen3.5-9B-Q6_K.gguf" }),
    [string]$LlamaCppServerCommand = $(if ($env:EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND) { $env:EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND } elseif ($IsLinux) { & { $root = Split-Path -Parent $PSScriptRoot; $dirs = @(); if ($env:EXERCISE_MOTION_LLAMA_CPP_DIR) { $dirs += $env:EXERCISE_MOTION_LLAMA_CPP_DIR }; $dirs += (Join-Path $root "tools/llama.cpp/b13435"); foreach ($d in $dirs) { $c = Join-Path $d "llama-server"; if (Test-Path -LiteralPath $c -PathType Leaf) { return $c } }; Join-Path $root "tools/llama.cpp/llama-server" } } else { "C:\llama.cpp\current\llama-server.exe" }),
    [string]$LlamaCppMmproj = $(if ($env:EXERCISE_MOTION_LLAMA_CPP_MMPROJ) { $env:EXERCISE_MOTION_LLAMA_CPP_MMPROJ } elseif ($IsLinux -and (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen4-35B-A3B-UD-IQ4_XS/mmproj-BF16.gguf") -PathType Leaf)) { Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen4-35B-A3B-UD-IQ4_XS/mmproj-BF16.gguf" } else { Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen3.5-9B-Q6_K/mmproj-BF16.gguf" }),
    [AllowEmptyString()]
    [string]$LlamaCppMtpModel = "",
    [int]$LlamaCppSpecDraftNMax = 3,
    [string]$TextLlamaCppModel = (Join-Path (Split-Path -Parent $PSScriptRoot) "models/Qwen3.5-9B-Q6_K/Qwen3.5-9B-Q6_K.gguf"),
    [AllowEmptyString()]
    [string]$TextLlamaCppMmproj = "",
    [string]$LlamaCppBackend = "gpu",
    [double]$LlamaCppTemperature = 0.0,
    [Nullable[double]]$LlamaCppTopP = 1.0,
    [Nullable[int]]$LlamaCppTopK = 0,
    [Nullable[int]]$LlamaCppCtxSize = 49152,
    [Nullable[int]]$LlamaCppBatchSize = 1024,
    [Nullable[int]]$LlamaCppUBatchSize = 512,
    [string]$LlamaCppFlashAttn = "on",
    [string]$LlamaCppCacheTypeK = "q8_0",
    [string]$LlamaCppCacheTypeV = "q8_0",
    # Three 16K slots retain the existing 48K cache budget and fit longer source reviews.
    [Nullable[int]]$LlamaCppParallel = 3,
    [Nullable[int]]$LlamaCppThreadsHttp = 8,
    [Nullable[int]]$LlamaCppCacheReuse,
    [string]$LlamaCppFit = "on",
    [Nullable[int]]$LlamaCppFitCtx = 49152,
    [Nullable[int]]$LlamaCppFitTarget = 2048,
    [Nullable[int]]$LlamaCppImageMinTokens = 1024,
    # Opt-in only. A different image floor requires a separate discovery session.
    [ValidateRange(1, 2147483647)]
    [Nullable[int]]$DiscoveryImageMinTokens,
    [Nullable[int]]$LlamaCppImageMaxTokens = 2048,
    [Nullable[int]]$LlamaCppMtmdBatchMaxTokens = 768,
    [bool]$LlamaCppMmap = $true,
    [bool]$LlamaCppMlock = $false,
    [Nullable[int]]$LlamaCppReasoningBudget = 64,
    [string]$LlamaCppReasoningBudgetMessage = "Now stop thinking and return the JSON object.",
    [bool]$KeepLlamaCppServer = $false,
    [double]$LlamaCppServerStartupTimeoutSeconds = 180.0,
    [double]$LlamaCppRequestTimeoutSeconds = 240.0,
    # Shared llama.cpp server (SHARED_LLAMA_SERVER.md). The run loop starts it
    # before contract prefetch and passes its session to each wave.
    [switch]$SharedLlamaServer,
    # Join an already supervised shared server without taking ownership of its lease.
    [switch]$AttachExistingSharedLlamaServer,
    # Run only the shared-server supervisor. No workout plan or generation is loaded.
    [Parameter(Mandatory = $true, ParameterSetName = "SharedServerOnly")]
    [switch]$SharedLlamaServerOnly,
    [string]$SharedLlamaServerSessionDir,
    [double]$SharedLlamaServerStopDrainTimeoutSeconds = 120.0,
    [ValidateSet("debug", "full")]
    [string]$ArtifactRetention = "debug",
    [int]$ProgressIntervalSeconds = 90,
    [switch]$DetailedProgressLogs,
    [Parameter(ValueFromRemainingArguments = $true)]
    [object[]]$RemainingArguments = @()
)

# A desktop-launched terminal shares the app's OOM policy. Start the entire
# pipeline in a sibling scope before creating any workers or model servers.
if ($IsLinux -and (Test-Path "$env:XDG_RUNTIME_DIR/systemd/private") -and
    (Get-Content -Raw /proc/self/cgroup) -notmatch '/mwa-motion-\d+\.scope(?:/|$)') {
    $launcher = Join-Path $PSScriptRoot 'motion_memory_scope.py'
    $scopePython = Join-Path (Split-Path -Parent $PSScriptRoot) '.venv-linux/bin/python'
    if (-not (Test-Path -LiteralPath $scopePython)) { $scopePython = 'python3' }
    # Keep array/switch semantics for both -File and in-process callers.
    $parameters = @{}
    foreach ($pair in $PSBoundParameters.GetEnumerator()) {
        $value = $pair.Value
        if ($value -is [switch]) { $value = [bool]$value }
        $parameters[$pair.Key] = $value
    }
    $invoke = {
        $bound = ConvertFrom-Json -AsHashtable -InputObject $args[1]
        & $args[0] @bound
        if (-not $?) { exit $LASTEXITCODE }
    }
    & $scopePython $launcher (Join-Path $PSHOME 'pwsh') -NoProfile -CommandWithArgs $invoke.ToString() `
        $PSCommandPath (ConvertTo-Json -Compress -Depth 10 -InputObject $parameters)
    exit $LASTEXITCODE
}

# v2 (generate-plan) is the default engine; MWA_MOTION_ENGINE=legacy switches back. Exercises v2 rejects or
# blocks go to legacy one by one and share one package. A request v2 cannot serve at all continues below with
# legacy and the original parameters.
if ($env:MWA_MOTION_ENGINE -and $env:MWA_MOTION_ENGINE -notin @("v2", "legacy")) {
    throw "Unknown MWA_MOTION_ENGINE value '$($env:MWA_MOTION_ENGINE)'; use v2 or legacy."
}
if ($env:MWA_MOTION_ENGINE -ne 'legacy') {
    # AllowDirtyWorktree, SpeedProfile and the progress log settings tune legacy only; v2 always resumes.
    $v2Parameters = @("WorkoutPlanJson", "WorkspaceRoot", "MobilePackageOutputJson",
        "IncrementalMobilePackageOutputJson", "OnlyExerciseName", "OnlyExerciseId", "OnlyExerciseSlug",
        "InvocationRunId", "ReuseExistingSelected", "RetainedSelectionsOnly", "PythonCommand", "LlamaCppBaseUrl",
        "SpeedProfile", "AllowDirtyWorktree", "ProgressIntervalSeconds", "DetailedProgressLogs")
    if ($RetainedSelectionsOnly) { $v2Parameters += "RequireReconstructionCache" }
    $v2Unsupported = @($PSBoundParameters.Keys | Where-Object { $_ -notin $v2Parameters } | Sort-Object)
    if ($v2Unsupported.Count -gt 0) {
        Write-Host "v2 not used, running legacy: no v2 equivalent for $($v2Unsupported -join ', ')"
    } else {
        $v2Root = Split-Path -Parent $PSScriptRoot
        $v2Path = { param($path) $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($path) }
        $v2Python = if ($PythonCommand) { $PythonCommand } elseif ($env:EXERCISE_MOTION_PYTHON) { $env:EXERCISE_MOTION_PYTHON } `
            elseif ($IsLinux) { Join-Path $v2Root ".venv-linux/bin/python" } else { "python" }
        $v2Workspace = & $v2Path $WorkspaceRoot
        $v2Out = Join-Path $v2Workspace "v2"
        $v2Plan = & $v2Path $WorkoutPlanJson
        $v2RunId = if ($InvocationRunId) { $InvocationRunId } else { [guid]::NewGuid().ToString() }
        $v2Only = @()
        foreach ($value in @($OnlyExerciseName) + @($OnlyExerciseId) + @($OnlyExerciseSlug)) {
            if ($value) { $v2Only += @("--only", $value) }
        }
        $v2Args = @("-m", "exercise_motion_v2.orchestrate", "generate-plan", "--plan", $v2Plan,
            "--discover", "--out-dir", $v2Out, "--report-dir", $v2Workspace, "--run-id", $v2RunId) + $v2Only
        foreach ($map in @(@("--contracts-dir", $env:MWA_MOTION_CONTRACTS_DIR), @("--video-map", $env:MWA_MOTION_VIDEO_MAP),
                @("--accessory-map", $env:MWA_MOTION_ACCESSORY_MAP), @("--acting-side-map", $env:MWA_MOTION_ACTING_SIDE_MAP))) {
            if ($map[1]) { $v2Args += @($map[0], (& $v2Path $map[1])) }
        }
        $v2Incremental = if ($IncrementalMobilePackageOutputJson) { & $v2Path $IncrementalMobilePackageOutputJson } else { $null }
        if ($v2Incremental) { $v2Args += @("--incremental-package", $v2Incremental) }
        if ($RetainedSelectionsOnly) { $v2Args += "--retained-only" }
        if ($PSBoundParameters.ContainsKey("LlamaCppBaseUrl")) { $v2Args += @("--llama-url", $LlamaCppBaseUrl) }
        $v2Package = if ($MobilePackageOutputJson) { & $v2Path $MobilePackageOutputJson } else { $null }
        $v2Status = Join-Path $v2Out "plan_status.json"
        Push-Location $v2Root
        try { & $v2Python @v2Args; $v2Exit = $LASTEXITCODE } finally { Pop-Location }
        if ($v2Exit -in @(75, 130)) { exit $v2Exit }
        if ($v2Exit -in @(0, 1) -and (Test-Path -LiteralPath $v2Status)) {
            # Fallback is per exercise: accepted v2 movements are kept and legacy runs only for the rest.
            $v2Merge = @("-m", "exercise_motion_v2.orchestrate.plan_merge")
            $v2Selection = @("--plan", $v2Plan, "--status", $v2Status) + $v2Only
            Push-Location $v2Root
            try {
                $v2Pending = @(& $v2Python @v2Merge pending @v2Selection | Where-Object { $_ })
                $v2PendingExit = $LASTEXITCODE
            } finally { Pop-Location }
            if ($v2PendingExit -eq 0) {
                # The incremental package keeps each successful legacy exercise even if another one fails.
                $v2Legacy = Join-Path $v2Out "legacy_package.json"
                Remove-Item -LiteralPath $v2Legacy -Force -ErrorAction SilentlyContinue
                $legacyExit = 0
                if ($v2Pending.Count -gt 0) {
                    Write-Host "Running legacy for: $($v2Pending -join ', ')"
                    $legacyParameters = @{}
                    foreach ($pair in $PSBoundParameters.GetEnumerator()) { $legacyParameters[$pair.Key] = $pair.Value }
                    foreach ($name in @("MobilePackageOutputJson", "OnlyExerciseId", "OnlyExerciseSlug")) {
                        $legacyParameters.Remove($name)
                    }
                    $legacyParameters["OnlyExerciseName"] = [string[]]$v2Pending
                    $legacyParameters["IncrementalMobilePackageOutputJson"] = $v2Legacy
                    $legacyParameters["InvocationRunId"] = $v2RunId
                    $v2Engine = $env:MWA_MOTION_ENGINE
                    $env:MWA_MOTION_ENGINE = 'legacy'
                    try { & $PSCommandPath @legacyParameters; $legacyExit = $LASTEXITCODE }
                    catch {
                        $legacyExit = 1
                        Write-Warning "legacy did not finish every exercise: $($_.Exception.Message)"
                    } finally { $env:MWA_MOTION_ENGINE = $v2Engine }
                }
                $v2Merged = Join-Path $v2Out "workout_plan_with_movements.json"
                $v2MergeArgs = @("--legacy", $v2Legacy, "--out", $v2Merged, "--report-dir", $v2Workspace,
                    "--run-id", $v2RunId, "--legacy-exit", "$legacyExit")
                if ($v2Incremental) { $v2MergeArgs += @("--incremental-package", $v2Incremental) }
                Remove-Item -LiteralPath $v2Merged -Force -ErrorAction SilentlyContinue
                Push-Location $v2Root
                try {
                    & $v2Python @v2Merge merge @v2Selection @v2MergeArgs
                    $v2MergeExit = $LASTEXITCODE
                } finally { Pop-Location }
                if ($v2Package -and (Test-Path -LiteralPath $v2Merged)) {
                    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $v2Package) | Out-Null
                    Copy-Item -LiteralPath $v2Merged -Destination $v2Package -Force
                }
                if ($legacyExit -eq 130) { exit 130 }
                exit $v2MergeExit
            }
        }
        Write-Host "v2 not used, running legacy: generate-plan exited $v2Exit"
    }
}

if (-not $PSBoundParameters.ContainsKey("LlamaCppServerCommand") -and [string]::IsNullOrWhiteSpace($env:EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND)) {
    $userLlamaCppServerCommand = [Environment]::GetEnvironmentVariable("EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND", "User")
    if (-not [string]::IsNullOrWhiteSpace($userLlamaCppServerCommand)) {
        $LlamaCppServerCommand = $userLlamaCppServerCommand
    }
}

$useBasalt = $false
$parallelFeatures = $false
if ($IsLinux -and $LlamaCppBackend -eq "gpu" -and -not $SkipVisionRanking -and
    -not $env:CUDA_VISIBLE_DEVICES -and -not $env:EXERCISE_MOTION_LLAMA_CPP_SERVER_COMMAND -and
    -not $env:EXERCISE_MOTION_LLAMA_CPP_MODEL -and -not $env:EXERCISE_MOTION_LLAMA_CPP_MMPROJ -and
    -not $PSBoundParameters.ContainsKey("LlamaCppBaseUrl") -and -not $PSBoundParameters.ContainsKey("LlamaCppModel") -and
    -not $PSBoundParameters.ContainsKey("LlamaCppServerCommand") -and -not $PSBoundParameters.ContainsKey("LlamaCppMmproj") -and
    (-not $PSBoundParameters.ContainsKey("SharedLlamaServer") -or $SharedLlamaServer)) {
    $basaltBin = Join-Path $HOME ".local/bin/basalt-serve"
    $basaltModel = Join-Path $HOME ".local/share/basalt-ada/models/Qwen4-35B-A3B-NVFP4.basalt"
    if ((Test-Path -LiteralPath $basaltBin -PathType Leaf) -and (Test-Path -LiteralPath $basaltModel -PathType Leaf) -and
        (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
        $gpuNames = @(& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null)
        $useBasalt = $gpuNames.Count -ge 2 -and $gpuNames[0] -match '4070 SUPER' -and $gpuNames[1] -match 'P40'
    }
    if ($useBasalt) {
        $SharedLlamaServer = $true
        $LlamaCppBaseUrl = "http://127.0.0.1:8095"
        $LlamaCppModel = "qwen4-35b-a3b-nvfp4"
        if (-not $PSBoundParameters.ContainsKey("TextLlamaCppModel")) { $TextLlamaCppModel = "qwen4-35b-a3b-nvfp4" }
        if (-not $PSBoundParameters.ContainsKey("LlamaCppMmproj")) { $LlamaCppMmproj = "" }
        $LlamaCppServerCommand = $basaltBin
        if (-not $PSBoundParameters.ContainsKey("LlamaCppParallel")) { $LlamaCppParallel = 4 }
        if (-not $PSBoundParameters.ContainsKey("LlamaCppCtxSize")) { $LlamaCppCtxSize = 65536 }
        if (-not $PSBoundParameters.ContainsKey("LlamaCppFitCtx")) { $LlamaCppFitCtx = 65536 }
    }
}

. (Join-Path $PSScriptRoot "motion_validation_policy.ps1")
$SelectionValidationPolicyVersion = Get-MotionSelectionValidationPolicyVersion
$SourceSelectionPolicyVersion = Get-MotionPythonValidationPolicyConstant -Name 'SOURCE_SELECTION_POLICY_VERSION' -Module 'source_validation/source_metrics.py'
$ExactSourcePhaseValidationPolicyVersion = Get-MotionPythonValidationPolicyConstant -Name 'EXACT_SOURCE_PHASE_VALIDATION_POLICY_VERSION' -Module 'contracts/phase_receipt.py'
$SourceSelectionClearancePolicyVersion = Get-MotionPythonValidationPolicyConstant -Name 'SOURCE_SELECTION_CLEARANCE_POLICY_VERSION' -Module 'source_validation/source_metrics.py'
$RetainedSelectedRevalidationVersion = Get-MotionRetainedSelectedRevalidationVersion
$StagedWaveAmbiguousRecoveryExitCode = 76
$StagedWaveAmbiguousRecoveryStatus = "ambiguous_recovery"

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "platform_common.ps1")
$hiddenWindow = Get-HiddenWindowParameters
. (Join-Path $PSScriptRoot "reconstruction_compat.ps1")
$reconstructionCompatPath = (Join-Path $PSScriptRoot "reconstruction_compat.ps1").Replace("'", "''")
$script:ReconstructionJobInitialization = [scriptblock]::Create(". '$reconstructionCompatPath'")
Import-Module (Join-Path $PSScriptRoot "motion_source_identity.psm1") -Force
. (Join-Path $PSScriptRoot "motion_run_interrupt.ps1")
trap {
    if (
        $_.Exception -is [System.Management.Automation.PipelineStoppedException] -or
        (Test-MotionRunCancelRequested)
    ) {
        Write-MotionInterruptReceived
        exit 130
    }
    throw $_
}

$script:LastProgressDetailByLogPath = @{}
$script:LiveLogStateByPath = @{}
$script:LastStagedWaveCheckpointVersionByPath = @{}
$script:StagedWaveCheckpointStageCacheByPath = @{}
$script:AnnouncedIndividualGeneration = $false
$script:GvhmrWorkerStartedOnce = $false
$discoveryStagePolicyVersion = 5
$sourceDownloadStagePolicyVersion = 2
# Scheduler timeline telemetry (<WorkspaceRoot>/scheduler_timeline.json). This
# run's state starts empty; the file is written lazily on the first event and
# never appended to a pre-existing timeline.
$script:SchedulerTimelineRunStartedAtUtc = (Get-Date).ToUniversalTime().ToString("o")
$script:SchedulerTimelinePath = $null
$script:SchedulerTimelineItemsBySlug = @{}
$script:SchedulerTimelineWaves = @()

function Assert-MotionRuntimeHealthy {
    $path = $env:EXERCISE_MOTION_RUNTIME_ERROR
    if ($path -and (Test-Path -LiteralPath $path -PathType Leaf)) {
        $failure = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
        throw "Fatal $($failure.stage) error: $($failure.error)"
    }
}

function Invoke-BoundedMotionDocker {
    param([string[]]$Arguments, [int]$TimeoutSeconds = 10)
    $global:LASTEXITCODE = -1
    $info = [System.Diagnostics.ProcessStartInfo]::new("docker")
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    foreach ($argument in $Arguments) { $info.ArgumentList.Add($argument) }
    $process = [System.Diagnostics.Process]::Start($info)
    try {
        $output = $process.StandardOutput.ReadToEndAsync()
        $errors = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            $process.Kill($true)
            throw "Docker $($Arguments[0]) timed out after ${TimeoutSeconds}s. Check Docker Desktop and disk space before resuming."
        }
        $global:LASTEXITCODE = $process.ExitCode
        if ($output.Result) { $output.Result.TrimEnd() }
        if ($errors.Result) { Write-Error -Message $errors.Result.TrimEnd() -ErrorAction Continue }
    } finally {
        $process.Dispose()
    }
}

function Get-RepoRoot {
    return (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
}

function Resolve-StrictPath {
    param([string]$PathValue)
    return (Resolve-Path -LiteralPath $PathValue).Path
}

function Resolve-CudaPosePrefilterDevice {
    param([string]$Device)
    $value = if ([string]::IsNullOrWhiteSpace($Device)) { "cuda" } else { $Device.Trim() }
    $lower = $value.ToLowerInvariant()
    if ($lower -eq "cuda" -or $lower -eq "0" -or $lower -match "^cuda:\d+$") {
        return $lower
    }
    if ($lower -eq "gpu") {
        return "cuda"
    }
    throw "YOLO pose prefilter must use CUDA. Set -PosePrefilterDevice cuda or cuda:0, or pass -SkipPosePrefilter to disable it."
}

function ConvertTo-Slug {
    param([string]$Value)
    $slug = $Value.ToLowerInvariant() -replace "[^a-z0-9]+", "-"
    $slug = $slug.Trim("-")
    if ([string]::IsNullOrWhiteSpace($slug)) {
        return "exercise"
    }
    return $slug
}

function ConvertTo-StringSet {
    param([string[]]$Values)
    $set = @{}
    foreach ($value in @($Values)) {
        if (-not [string]::IsNullOrWhiteSpace($value)) {
            $set[$value.Trim().ToLowerInvariant()] = $true
        }
    }
    return $set
}

function Get-ArgumentArraySha256 {
    param([string[]]$Arguments)

    $signatureText = [string]::Join("`u{001f}", @($Arguments))
    $signatureBytes = [System.Text.Encoding]::UTF8.GetBytes($signatureText)
    return [Convert]::ToHexString(
        [System.Security.Cryptography.SHA256]::HashData($signatureBytes)
    ).ToLowerInvariant()
}

function Get-DiscoverySemanticArgumentArraySha256 {
    param([string[]]$Arguments)

    $operationalOptions = @('--out-json')
    $semanticArguments = [System.Collections.Generic.List[string]]::new()
    for ($index = 0; $index -lt $Arguments.Count; $index += 1) {
        $argument = [string]$Arguments[$index]
        if ($operationalOptions -contains $argument) {
            $index += 1
            continue
        }
        if (@($operationalOptions | Where-Object { $argument.StartsWith("$_=", [StringComparison]::Ordinal) }).Count -gt 0) {
            continue
        }
        $semanticArguments.Add($argument)
    }
    $signatureText = "discovery-semantic-v1`u{001f}" + [string]::Join("`u{001f}", $semanticArguments.ToArray())
    $signatureBytes = [System.Text.Encoding]::UTF8.GetBytes($signatureText)
    return [Convert]::ToHexString(
        [System.Security.Cryptography.SHA256]::HashData($signatureBytes)
    ).ToLowerInvariant()
}

function Add-LlamaCppTextArgs {
    param([string[]]$Arguments)
    $result = @($Arguments)
    if ($useBasalt) { $result += "--llama-cpp-mmproj=" }
    if (-not [string]::IsNullOrWhiteSpace($TextLlamaCppModel)) {
        $result += @("--text-llama-cpp-model", $TextLlamaCppModel)
    }
    if (-not [string]::IsNullOrWhiteSpace($TextLlamaCppMmproj)) {
        $result += @("--text-llama-cpp-mmproj", $TextLlamaCppMmproj)
    }
    # Contracts must use the SAME model as the vision server: a mismatched
    # contract model forced a server model swap around every uncached contract
    # generation (~2x40s), and it structurally cannot be served by the shared
    # inference server (attach-time validation refuses serving two models).
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppModel)) {
        $result += @("--exercise-contract-llama-cpp-model", $LlamaCppModel)
    }
    return $result
}

function Add-LlamaCppTuningArgs {
    param([string[]]$Arguments, [Nullable[int]]$ImageMinTokens = $LlamaCppImageMinTokens)
    $result = @($Arguments)
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppMtpModel)) {
        $result += @("--llama-cpp-mtp-model", $LlamaCppMtpModel, "--llama-cpp-spec-draft-n-max", "$LlamaCppSpecDraftNMax")
    } else {
        $result += "--no-llama-cpp-mtp"
    }
    if ($null -ne $LlamaCppCtxSize) {
        $result += @("--llama-cpp-ctx-size", "$LlamaCppCtxSize")
    }
    if ($null -ne $LlamaCppBatchSize) {
        $result += @("--llama-cpp-batch-size", "$LlamaCppBatchSize")
    }
    if ($null -ne $LlamaCppUBatchSize) {
        $result += @("--llama-cpp-ubatch-size", "$LlamaCppUBatchSize")
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppFlashAttn)) {
        $result += @("--llama-cpp-flash-attn", $LlamaCppFlashAttn)
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppCacheTypeK)) {
        $result += @("--llama-cpp-cache-type-k", $LlamaCppCacheTypeK)
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppCacheTypeV)) {
        $result += @("--llama-cpp-cache-type-v", $LlamaCppCacheTypeV)
    }
    if ($null -ne $LlamaCppThreadsHttp) {
        $result += @("--llama-cpp-threads-http", "$LlamaCppThreadsHttp")
    }
    if ($null -ne $LlamaCppCacheReuse) {
        $result += @("--llama-cpp-cache-reuse", "$LlamaCppCacheReuse")
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppFit)) {
        $result += @("--llama-cpp-fit", $LlamaCppFit)
    }
    if ($null -ne $LlamaCppFitCtx) {
        $result += @("--llama-cpp-fit-ctx", "$LlamaCppFitCtx")
    }
    if ($null -ne $LlamaCppFitTarget) {
        $result += @("--llama-cpp-fit-target", "$LlamaCppFitTarget")
    }
    if ($null -ne $ImageMinTokens) {
        $result += @("--llama-cpp-image-min-tokens", "$ImageMinTokens")
    }
    if ($null -ne $LlamaCppImageMaxTokens) {
        $result += @("--llama-cpp-image-max-tokens", "$LlamaCppImageMaxTokens")
    }
    if ($null -ne $LlamaCppMtmdBatchMaxTokens) {
        $result += @("--llama-cpp-mtmd-batch-max-tokens", "$LlamaCppMtmdBatchMaxTokens")
    }
    if (-not $LlamaCppMmap) {
        $result += "--no-llama-cpp-mmap"
    }
    if ($LlamaCppMlock) {
        $result += "--llama-cpp-mlock"
    }
    return $result
}

function Ensure-LlamaCppParallelContext {
    $minContextPerSlot = 16384
    $parallelSlots = if ($null -ne $LlamaCppParallel) { [Math]::Max(1, [int]$LlamaCppParallel) } else { 1 }
    $minTotalContext = $parallelSlots * $minContextPerSlot
    if ($null -ne $LlamaCppCtxSize -and $LlamaCppCtxSize -lt $minTotalContext) {
        Write-Host ("Raising llama.cpp ctx-size from {0} to {1} so {2} parallel slot(s) keep at least {3} context tokens each." -f $LlamaCppCtxSize, $minTotalContext, $parallelSlots, $minContextPerSlot)
        $script:LlamaCppCtxSize = $minTotalContext
    }
    if ($null -ne $LlamaCppFitCtx -and $null -ne $LlamaCppCtxSize -and $LlamaCppFitCtx -lt $LlamaCppCtxSize) {
        Write-Host ("Raising llama.cpp fit-ctx from {0} to {1} to match ctx-size." -f $LlamaCppFitCtx, $LlamaCppCtxSize)
        $script:LlamaCppFitCtx = $LlamaCppCtxSize
    }
}

function ConvertTo-SlugSet {
    param([string[]]$Values)
    $set = @{}
    foreach ($value in @($Values)) {
        if (-not [string]::IsNullOrWhiteSpace($value)) {
            $set[(ConvertTo-Slug $value)] = $true
        }
    }
    return $set
}

function Resolve-StrictPathList {
    param([string[]]$PathValues)
    $resolved = @()
    foreach ($pathValue in @($PathValues)) {
        if (-not [string]::IsNullOrWhiteSpace($pathValue)) {
            $resolved += (Resolve-StrictPath $pathValue)
        }
    }
    return [string[]]$resolved
}

function Add-UnboundExclusionArguments {
    param(
        [string[]]$WorkspaceRoots,
        [string[]]$CandidateJsonPaths,
        [string[]]$VideoIds,
        [string[]]$Urls,
        [object[]]$UnboundArguments
    )

    $nextWorkspaceRoots = @($WorkspaceRoots)
    $nextCandidateJsonPaths = @($CandidateJsonPaths)
    $nextVideoIds = @($VideoIds)
    $nextUrls = @($Urls)

    foreach ($rawValue in @($UnboundArguments)) {
        $value = [string]$rawValue
        if ([string]::IsNullOrWhiteSpace($value) -or $value.StartsWith("-")) {
            continue
        }
        if (Test-Path -LiteralPath $value -PathType Container) {
            $nextWorkspaceRoots += $value
            continue
        }
        if (Test-Path -LiteralPath $value -PathType Leaf) {
            $nextCandidateJsonPaths += $value
            continue
        }
        if ($value -match "^https?://") {
            $nextUrls += $value
            continue
        }
        if ($value -match "^[A-Za-z0-9_-]{11}$") {
            $nextVideoIds += $value
            continue
        }
        Write-Warning "Ignoring unbound argument '$value'. If this was intended as an exclusion, pass an existing workspace directory, candidate JSON path, YouTube URL, or video id."
    }

    return [pscustomobject]@{
        workspaceRoots = [string[]]($nextWorkspaceRoots | Select-Object -Unique)
        candidateJsonPaths = [string[]]($nextCandidateJsonPaths | Select-Object -Unique)
        videoIds = [string[]]($nextVideoIds | Select-Object -Unique)
        urls = [string[]]($nextUrls | Select-Object -Unique)
    }
}

function Add-ExistingPath {
    param(
        [string[]]$Paths,
        [string]$CandidatePath
    )
    if (-not [string]::IsNullOrWhiteSpace($CandidatePath) -and (Test-Path -LiteralPath $CandidatePath)) {
        return [string[]]@($Paths + (Resolve-StrictPath $CandidatePath))
    }
    return [string[]]$Paths
}

function Get-PreviousCandidateJsonPaths {
    param(
        [string[]]$WorkspaceRoots,
        [string]$ExerciseSlug,
        # A prepared-candidates run installs its fixed source list at the same
        # path this scan collects; never exclude that file from this run.
        [string]$PreservePath
    )
    $paths = @()
    foreach ($workspaceRoot in @($WorkspaceRoots)) {
        if ([string]::IsNullOrWhiteSpace($workspaceRoot)) {
            continue
        }
        $exerciseWorkspace = Join-Path $workspaceRoot $ExerciseSlug
        $paths = Add-ExistingPath -Paths $paths -CandidatePath (Join-Path $exerciseWorkspace "youtube_candidates.json")
        $paths = Add-ExistingPath -Paths $paths -CandidatePath (Join-Path $exerciseWorkspace "selected/debug/youtube_candidates.full.json")
        $paths = Add-ExistingPath -Paths $paths -CandidatePath (Join-Path $exerciseWorkspace "bake/selection_manifest.json")
        $paths = Add-ExistingPath -Paths $paths -CandidatePath (Join-Path $exerciseWorkspace "selected/selection_manifest.json")
    }
    if (-not [string]::IsNullOrWhiteSpace($PreservePath)) {
        $paths = @($paths | Where-Object { [string]::Compare($_, $PreservePath, $true) -ne 0 })
    }
    return [string[]]($paths | Select-Object -Unique)
}

function Resolve-MotionPythonCommand {
    param([string]$ConfiguredCommand)
    if (-not [string]::IsNullOrWhiteSpace($ConfiguredCommand)) {
        return $ConfiguredCommand
    }
    if (-not [string]::IsNullOrWhiteSpace($env:EXERCISE_MOTION_PYTHON)) {
        return $env:EXERCISE_MOTION_PYTHON
    }
    if ($IsLinux) {
        $localPython = Join-Path (Split-Path -Parent $PSScriptRoot) '.venv-linux/bin/python'
        if (Test-Path -LiteralPath $localPython) { return $localPython }
        return "python3"
    }
    $localCudaPython = Join-Path (Split-Path -Parent $PSScriptRoot) '.scratch/exercise-motion-cuda-venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $localCudaPython) {
        return $localCudaPython
    }
    $cudaPython = "C:\Users\gabri\miniconda3\envs\mwa-motion-cuda\python.exe"
    if (Test-Path -LiteralPath $cudaPython) {
        return $cudaPython
    }
    return "python"
}

function Invoke-PythonModule {
    param([string[]]$Arguments, [string]$StandardInputText)
    if ($PSBoundParameters.ContainsKey("StandardInputText")) {
        $StandardInputText | & $PythonCommand @Arguments | Write-Output
    } else {
        & $PythonCommand @Arguments | Write-Output
    }
    $pythonExitCode = $LASTEXITCODE
    if ((Test-MotionRunCancelRequested) -or $pythonExitCode -eq 130) {
        Write-MotionInterruptReceived
        exit 130
    }
    if ($pythonExitCode -ne 0) {
        throw "python command failed with exit code $pythonExitCode."
    }
}

function Get-ObjectProperty {
    param(
        [object]$Object,
        [string]$Name
    )
    if ($null -eq $Object) {
        return $null
    }
    if ($Object -is [System.Collections.IDictionary] -and $Object.Contains($Name)) {
        return $Object[$Name]
    }
    if ($Object.PSObject.Properties.Name -contains $Name) {
        return $Object.$Name
    }
    return $null
}

function Resolve-WaveSourceSelectionPolicyVersion {
    param([object]$Source)

    $reportedVersion = Get-ObjectProperty -Object $Source -Name 'sourceSelectionPolicyVersion'
    if ($null -ne $reportedVersion -and [int]$reportedVersion -gt 0) {
        return [int]$reportedVersion
    }
    if ([int]$SourceSelectionPolicyVersion -gt 0) {
        return [int]$SourceSelectionPolicyVersion
    }
    throw 'Cannot persist a source-turn cursor without a valid source-selection policy version.'
}

function Write-CanonicalSourceTurnCursor {
    param(
        [object]$WorkItem,
        [object]$WaveState,
        [ValidateSet('next_source_candidate', 'bounded_source_discovery')]
        [string]$Transition
    )

    $resumePath = Join-Path $WorkItem.bakeWorkspace 'source_turn_resume.json'
    $handoffPath = Join-Path $WorkItem.bakeWorkspace ('.source_turn_handoff.{0}.json' -f [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $WorkItem.bakeWorkspace -Force | Out-Null
    try {
        # Hand the complete Python-produced item receipt to Python. The runner
        # does not reconstruct the cursor contract or identity fields.
        $WaveState | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $handoffPath -Encoding UTF8
        Invoke-PythonModule -Arguments @(
            '-m', 'exercise_motion_pkg.source_turn_cursor_cli',
            '--wave-state-json', $handoffPath,
            '--exercise-plan-json', $WorkItem.exercisePlanPath,
            '--cursor-path', $resumePath,
            '--source-review-turn-id', $sourceReviewTurnId,
            '--transition', $Transition
        )
    } finally {
        Remove-Item -LiteralPath $handoffPath -Force -ErrorAction SilentlyContinue
    }
}

function Get-OptionalDouble {
    param([object]$Value)
    if ($null -eq $Value) {
        return $null
    }
    try {
        return [double]$Value
    } catch {
        return $null
    }
}

function Add-OptionalSeconds {
    param(
        [object]$Current,
        [object]$Value
    )
    $currentValue = Get-OptionalDouble -Value $Current
    if ($null -eq $currentValue) {
        $currentValue = 0.0
    }
    $nextValue = Get-OptionalDouble -Value $Value
    if ($null -eq $nextValue) {
        return [Math]::Round($currentValue, 3)
    }
    return [Math]::Round(($currentValue + $nextValue), 3)
}

function Get-CandidateManifestCounts {
    param([string]$Path, [object]$Payload)
    $counts = [ordered]@{
        candidateCount = 0
        recommendedCount = 0
    }
    if ($null -eq $Payload -and ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path))) {
        return $counts
    }
    try {
        if ($null -eq $Payload) {
            $Payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
        }
        foreach ($exercise in @($payload.exercises)) {
            foreach ($item in @($exercise.candidates)) {
                $counts.candidateCount += 1
                if ("$($item.status)".ToLowerInvariant() -eq "recommended") {
                    $counts.recommendedCount += 1
                }
            }
        }
    } catch {
        return $counts
    }
    return $counts
}

function Get-DefinitionReviewReason {
    param([object]$Payload)
    $entry = @($Payload.exercises | Where-Object { $_.status -eq "needs_definition_review" } | Select-Object -First 1)
    if ($entry.Count -eq 0 -and $Payload.status -eq "needs_definition_review") {
        $entry = @($Payload)
    }
    if ($entry.Count -eq 0) { return $null }
    $reason = [string]$entry[0].reason
    if ([string]::IsNullOrWhiteSpace($reason)) { return "Target action definition is unresolved." }
    return $reason
}

function Get-SchedulerTimelineTimestamp {
    return (Get-Date).ToUniversalTime().ToString("o")
}

function Write-SchedulerTimeline {
    # Scheduler telemetry must never break a run: any write failure is swallowed.
    try {
        if ([string]::IsNullOrWhiteSpace($script:SchedulerTimelinePath)) {
            return
        }
        $timeline = [ordered]@{
            schemaVersion = 1
            runStartedAtUtc = $script:SchedulerTimelineRunStartedAtUtc
            items = @($script:SchedulerTimelineItemsBySlug.Values)
            waves = @($script:SchedulerTimelineWaves)
        }
        $timeline | ConvertTo-Json -Depth 16 | Set-Content -LiteralPath $script:SchedulerTimelinePath -Encoding UTF8
    } catch {
        Write-Verbose "Scheduler timeline write failed: $($_.Exception.Message)"
    }
}

function Add-SchedulerTimelineItemEvent {
    param(
        [Parameter(Mandatory = $true)]
        [object]$WorkItem,
        [string]$ReadyReason,
        [switch]$MarkEnqueued,
        [string]$WaveId,
        [switch]$MarkAdmitted,
        [switch]$MarkAccepted,
        [string]$FinalStatus,
        [string]$Timestamp
    )

    try {
        $slug = "$($WorkItem.exerciseSlug)"
        if ([string]::IsNullOrWhiteSpace($slug) -or [string]::IsNullOrWhiteSpace($script:SchedulerTimelinePath)) {
            return
        }
        $item = $script:SchedulerTimelineItemsBySlug[$slug]
        if ($null -eq $item) {
            $item = [ordered]@{
                exerciseId = "$($WorkItem.exerciseId)"
                exerciseSlug = $slug
                readyAtUtc = $null
                readyReason = $null
                enqueuedAtUtc = $null
                waveId = $null
                admittedAtUtc = $null
                firstAcceptedAtUtc = $null
                materializedAtUtc = $null
                finalStatus = $null
            }
            $script:SchedulerTimelineItemsBySlug[$slug] = $item
        }
        $now = if ([string]::IsNullOrWhiteSpace($Timestamp)) { Get-SchedulerTimelineTimestamp } else { $Timestamp }
        # readyAtUtc/readyReason record when the item first became ready.
        if (-not [string]::IsNullOrWhiteSpace($ReadyReason) -and [string]::IsNullOrWhiteSpace("$($item['readyReason'])")) {
            $item["readyAtUtc"] = $now
            $item["readyReason"] = $ReadyReason
        }
        if ($MarkEnqueued -and [string]::IsNullOrWhiteSpace("$($item['enqueuedAtUtc'])")) {
            $item["enqueuedAtUtc"] = $now
        }
        if ($MarkAdmitted) {
            $item["waveId"] = $WaveId
            $item["admittedAtUtc"] = $now
        }
        if ($MarkAccepted -and [string]::IsNullOrWhiteSpace("$($item['firstAcceptedAtUtc'])")) {
            $item["firstAcceptedAtUtc"] = $now
        }
        if (-not [string]::IsNullOrWhiteSpace($FinalStatus)) {
            $item["finalStatus"] = $FinalStatus
            if ($FinalStatus -eq "materialized" -and [string]::IsNullOrWhiteSpace("$($item['materializedAtUtc'])")) {
                $item["materializedAtUtc"] = $now
            }
        }
        Write-SchedulerTimeline
    } catch {
        Write-Verbose "Scheduler timeline item event failed: $($_.Exception.Message)"
    }
}

function Add-SchedulerTimelineWaveEvent {
    param(
        [Parameter(Mandatory = $true)]
        [string]$WaveId,
        [Parameter(Mandatory = $true)]
        [string]$AdmissionReason,
        [Parameter(Mandatory = $true)]
        [int]$ItemCount,
        [Parameter(Mandatory = $true)]
        [int]$ConcurrentWaveCountAtAdmission,
        [string]$Timestamp
    )

    try {
        if ([string]::IsNullOrWhiteSpace($script:SchedulerTimelinePath)) {
            return
        }
        $script:SchedulerTimelineWaves += [ordered]@{
            waveId = $WaveId
            admittedAtUtc = if ([string]::IsNullOrWhiteSpace($Timestamp)) { Get-SchedulerTimelineTimestamp } else { $Timestamp }
            admissionReason = $AdmissionReason
            itemCount = $ItemCount
            concurrentWaveCountAtAdmission = $ConcurrentWaveCountAtAdmission
        }
        Write-SchedulerTimeline
    } catch {
        Write-Verbose "Scheduler timeline wave event failed: $($_.Exception.Message)"
    }
}

function Get-SelectionTimingSummary {
    param([object]$Selection)
    $summary = [ordered]@{
        totalSeconds = $null
        candidateProcessingSeconds = $null
        processedCandidateCount = $null
        readyCandidateCount = $null
        reviewRankingSeconds = $null
        selectionMaterializationSeconds = $null
        sourcePreparationSeconds = 0.0
        reconstructionRunSeconds = 0.0
        reconstructionDockerLockWaitSeconds = 0.0
        previewBakeSeconds = 0.0
        reconstructionGeneratedCount = 0
        reconstructionReusedCount = 0
        reconstructionExplicitCount = 0
        reconstructionNotUsedCount = 0
        warmReconstructionWorkerJobCount = 0
    }
    if ($null -eq $Selection) {
        return $summary
    }
    $pipelineTimings = Get-ObjectProperty -Object $Selection -Name "timings"
    foreach ($name in @("totalSeconds", "candidateProcessingSeconds", "processedCandidateCount", "readyCandidateCount", "reviewRankingSeconds", "selectionMaterializationSeconds")) {
        $summary[$name] = Get-ObjectProperty -Object $pipelineTimings -Name $name
    }
    foreach ($candidate in @(Get-ObjectProperty -Object $Selection -Name "candidateResults")) {
        $candidateTimings = Get-ObjectProperty -Object $candidate -Name "timings"
        $generationTimings = Get-ObjectProperty -Object $candidate -Name "generationTimings"
        $summary.sourcePreparationSeconds = Add-OptionalSeconds -Current $summary.sourcePreparationSeconds -Value (Get-ObjectProperty -Object $generationTimings -Name "sourcePreparationSeconds")
        $summary.previewBakeSeconds = Add-OptionalSeconds -Current $summary.previewBakeSeconds -Value (Get-ObjectProperty -Object $candidateTimings -Name "previewBakeSeconds")
        $reconstructionTiming = Get-ObjectProperty -Object $generationTimings -Name "reconstruction"
        if ((Get-ObjectProperty -Object $reconstructionTiming -Name "warmWorker") -eq $true) {
            $summary.warmReconstructionWorkerJobCount += 1
        }
        $summary.reconstructionRunSeconds = Add-OptionalSeconds -Current $summary.reconstructionRunSeconds -Value (Get-ObjectProperty -Object $reconstructionTiming -Name "elapsedSeconds")
        $summary.reconstructionDockerLockWaitSeconds = Add-OptionalSeconds -Current $summary.reconstructionDockerLockWaitSeconds -Value (Get-ObjectProperty -Object $reconstructionTiming -Name "dockerLockWaitSeconds")
        $reconstructionCacheStatus = [string](Get-ObjectProperty -Object $candidate -Name "reconstructionCacheStatus")
        if ([string]::IsNullOrWhiteSpace($reconstructionCacheStatus)) {
            $reconstructionCacheStatus = [string](Get-ObjectProperty -Object $reconstructionTiming -Name "cacheStatus")
        }
        switch -Regex ($reconstructionCacheStatus) {
            "^generated" { $summary.reconstructionGeneratedCount += 1; break }
            "^reused" { $summary.reconstructionReusedCount += 1; break }
            "^explicit" { $summary.reconstructionExplicitCount += 1; break }
            "^not_used" { $summary.reconstructionNotUsedCount += 1; break }
        }
    }
    return $summary
}

function Get-BakeFailureDecision {
    param([object]$WorkItem)
    # Archived manifests may be newer than selection_manifest.json.
    $decision = & $PythonCommand -m exercise_motion_pkg.failure_summary $WorkItem.bakeWorkspace --decision
    if ($LASTEXITCODE -ne 0) { throw "Cannot inspect failure evidence for $($WorkItem.exerciseName)" }
    return ($decision | ConvertFrom-Json -ErrorAction Stop)
}

function New-TerminalExerciseSummary {
    param(
        [object]$WorkItem,
        [string]$Status,
        [string]$ErrorMessage,
        [string]$Stage,
        [object]$ExitCode
    )
    $counts = Get-CandidateManifestCounts -Path $WorkItem.exerciseCandidatesPath
    return [ordered]@{
        exerciseId = $WorkItem.exerciseId
        exerciseName = $WorkItem.exerciseName
        status = $Status
        error = $ErrorMessage
        stage = $Stage
        exitCode = $ExitCode
        candidateCount = $counts.candidateCount
        recommendedCandidateCount = $counts.recommendedCount
        excludeCandidateJsonPaths = $WorkItem.excludeCandidateJsonPaths
        candidatesJsonPath = $WorkItem.exerciseCandidatesPath
        selectionManifestPath = Join-Path $WorkItem.bakeWorkspace "selection_manifest.json"
        logPath = $WorkItem.logPath
        selectedWearSkeletonPath = $null
        selectedPreviewVideoPath = $null
        selectedSourceVideoPath = $null
        selectedSourceVideoWebmPath = $null
        selectedSourceVideoOriginalPath = $null
        selectedSourceVideoMissing = $false
        selectedResults = @()
        selectedCandidateDebugPath = $null
        selectedCandidateDecisionsPath = $null
        attempts = @($WorkItem.attempts)
        timings = [ordered]@{
            prefetchSeconds = [Math]::Round([double]$WorkItem.prefetchSeconds, 3)
            prefetchReused = [bool]$WorkItem.prefetchReused
            discoverySeconds = [Math]::Round([double]$WorkItem.discoverySeconds, 3)
            discoveryReused = [bool]$WorkItem.discoveryReused
            sourceDownloadSeconds = [Math]::Round([double]$WorkItem.sourceDownloadSeconds, 3)
            primarySourceDownloadReused = [bool]$WorkItem.primarySourceDownloadReused
            fallbackSourceDownloadReused = [bool]$WorkItem.fallbackSourceDownloadReused
            bakeCommandSeconds = [Math]::Round([double]$WorkItem.bakeCommandSeconds, 3)
            bakeReused = [bool]$WorkItem.bakeReused
            discoveryAttempts = [int]$WorkItem.discoveryAttemptCount
            bakeAttempts = [int]$WorkItem.bakeAttemptCount
        }
    }
}

function Add-StagedWaveSummaryTimings {
    param([object]$Summary, [object]$WaveState, [object]$WaveResult, [string]$WaveId)
    if ($null -eq $Summary -or $null -eq $WaveState) { return }
    $reconstruction = Get-ObjectProperty -Object $WaveState -Name 'reconstruction'
    $attempts = @(Get-ObjectProperty -Object $reconstruction -Name 'attempts')
    $finalValidation = Get-ObjectProperty -Object $WaveState -Name 'finalValidation'
    $diagnostics = @(Get-ObjectProperty -Object $finalValidation -Name 'candidateDiagnostics')
    $Summary.timings.stagedWaveId = $WaveId
    $Summary.timings.stagedWaveElapsedSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $WaveResult -Name 'elapsedSeconds')
    $Summary.timings.sourceAttemptCount = @((Get-ObjectProperty -Object (Get-ObjectProperty -Object $WaveState -Name 'source') -Name 'attempts')).Count
    $Summary.timings.reconstructionGeneratedCount = @($attempts | Where-Object { $_.status -eq 'prepared' -and $_.cacheStatus -eq 'generated' }).Count
    $reconstructionSeconds = @($attempts | ForEach-Object { Get-OptionalDouble -Value $_.elapsedSeconds } | Where-Object { $null -ne $_ } | Measure-Object -Sum).Sum
    $Summary.timings.reconstructionSeconds = if ($null -eq $reconstructionSeconds) { 0.0 } else { [Math]::Round([double]$reconstructionSeconds, 3) }
    $Summary.timings.finalValidationSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $finalValidation -Name 'elapsedSeconds')
    $diagnosticSeconds = @($diagnostics | ForEach-Object { Get-OptionalDouble -Value (Get-ObjectProperty -Object $_.timings -Name 'totalSeconds') } | Where-Object { $null -ne $_ } | Measure-Object -Sum).Sum
    $Summary.timings.finalValidationDiagnosticSeconds = if ($null -eq $diagnosticSeconds) { 0.0 } else { [Math]::Round([double]$diagnosticSeconds, 3) }
    $Summary.finalValidationRejectionReasons = @($diagnostics | ForEach-Object { $_.reasons } | Where-Object { $null -ne $_ } | ForEach-Object { $_ } | Select-Object -Unique)
}

function New-ExerciseCandidateManifest {
    param(
        [object]$Exercise,
        [string]$OutPath
    )
    $manifest = [ordered]@{
        schemaVersion = 1
        sourcePlanPath = $definitionEffectivePlanPath
        generatedAt = (Get-Date).ToUniversalTime().ToString("o")
        ranking = $candidateManifest.ranking
        exercises = @($Exercise)
    }
    $manifest | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $OutPath -Encoding UTF8
}

function New-OneExercisePlanJson {
    param(
        [object]$Exercise,
        [string]$OutPath
    )
    $exerciseRecord = [ordered]@{
        id = [string]($Exercise.exerciseId ?? $Exercise.id ?? $Exercise.slug ?? $Exercise.exerciseName ?? "exercise")
        name = [string]($Exercise.exerciseName ?? $Exercise.name ?? $Exercise.id ?? "exercise")
    }
    foreach ($propertyName in @("sourceExerciseName", "equipmentQualifiedExerciseName", "exerciseNameRewrite", "motionContext", "definitionReadiness")) {
        if ($Exercise.PSObject.Properties.Name -contains $propertyName) {
            $exerciseRecord[$propertyName] = $Exercise.$propertyName
        }
    }
    $plan = [ordered]@{
        schemaVersion = 1
        sourcePlanPath = $definitionEffectivePlanPath
        exercises = @($exerciseRecord)
    }
    $plan | ConvertTo-Json -Depth 16 | Set-Content -LiteralPath $OutPath -Encoding UTF8
}

function Copy-SelectedFile {
    param(
        [string]$SourcePath,
        [string]$DestinationDirectory,
        [string]$DestinationFileName
    )
    if ([string]::IsNullOrWhiteSpace($SourcePath) -or -not (Test-Path -LiteralPath $SourcePath)) {
        return $null
    }
    New-Item -ItemType Directory -Force -Path $DestinationDirectory | Out-Null
    $destinationPath = Join-Path $DestinationDirectory $DestinationFileName
    Copy-Item -LiteralPath $SourcePath -Destination $destinationPath -Force
    return $destinationPath
}

function Copy-SelectedFinalRenderContactSheets {
    param(
        [object]$SelectionEntry,
        [string]$DestinationDirectory,
        [int]$OptionIndex
    )

    $ranking = Get-ObjectProperty -Object $SelectionEntry -Name "ranking"
    $rankingPayload = Get-ObjectProperty -Object $ranking -Name "payload"
    $finalValidation = Get-ObjectProperty -Object $rankingPayload -Name "finalOutputValidation"
    $renderEvidence = Get-ObjectProperty -Object $finalValidation -Name "renderEvidence"
    $sourcePaths = @(Get-ObjectProperty -Object $renderEvidence -Name "contactSheetPaths") |
        Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) }
    if ($sourcePaths.Count -eq 0) {
        throw "Selected option $OptionIndex has no final render contact sheets to retain."
    }

    $optionDirectory = Join-Path $DestinationDirectory ("final_render_evidence/option_{0:D2}" -f $OptionIndex)
    $copiedPaths = @()
    $sheetIndex = 1
    foreach ($sourcePath in $sourcePaths) {
        $sourcePath = [string]$sourcePath
        if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
            throw "Final render contact sheet is missing before artifact promotion: $sourcePath"
        }
        $extension = [System.IO.Path]::GetExtension($sourcePath)
        if ([string]::IsNullOrWhiteSpace($extension)) {
            $extension = ".jpg"
        }
        $fileName = "contact_sheet_{0:D2}{1}" -f $sheetIndex, $extension
        $destinationPath = Copy-SelectedFile `
            -SourcePath $sourcePath `
            -DestinationDirectory $optionDirectory `
            -DestinationFileName $fileName
        if ([string]::IsNullOrWhiteSpace($destinationPath) -or
            -not (Test-Path -LiteralPath $destinationPath -PathType Leaf)) {
            throw "Could not retain final render contact sheet: $sourcePath"
        }
        $copiedPaths += $destinationPath
        $sheetIndex += 1
    }
    return ,$copiedPaths
}

function Update-PackagedSelectionArtifactReferences {
    param(
        [string]$SelectionManifestPath,
        [int]$OptionIndex,
        [string]$SelectedOutputDirectory,
        [string]$AuditOutputDirectory,
        [string]$PackagedSkeletonPath,
        [string]$ReviewVideoPath,
        [string]$InputVideoPath,
        [string]$InputSourceVideoPath,
        [string]$PreviewHtmlPath,
        [string]$InteractivePreviewHtmlPath,
        [string[]]$ContactSheetPaths
    )

    if (-not (Test-Path -LiteralPath $SelectionManifestPath -PathType Leaf)) {
        throw "Selected output manifest disappeared before its artifact paths were updated."
    }
    $selection = Get-Content -LiteralPath $SelectionManifestPath -Raw | ConvertFrom-ReconstructionJson
    $selectedIndex = $OptionIndex - 1
    $selectedResults = @(Get-ObjectProperty -Object $selection -Name "selectedResults")
    $record = @($selectedResults | Where-Object {
        [int](Get-ObjectProperty -Object $_ -Name "selectedResultIndex") -eq $selectedIndex
    } | Select-Object -First 1)
    if ($record.Count -eq 0) {
        throw "Selected option $OptionIndex is missing from the copied selection manifest."
    }
    $record = $record[0]

    $sourceCandidateWorkspace = [string](Get-ObjectProperty -Object $record -Name "candidateWorkspace")
    if (-not [string]::IsNullOrWhiteSpace($sourceCandidateWorkspace)) {
        $record | Add-Member -NotePropertyName "sourceCandidateWorkspace" `
            -NotePropertyValue $sourceCandidateWorkspace -Force
        $record | Add-Member -NotePropertyName "candidateWorkspace" `
            -NotePropertyValue $SelectedOutputDirectory -Force
    }
    foreach ($propertyName in @("skeletonPath", "selectedWearSkeletonPath", "packagedWearSkeletonPath")) {
        $record | Add-Member -NotePropertyName $propertyName -NotePropertyValue $PackagedSkeletonPath -Force
    }
    foreach ($propertyName in @("reviewVideoPath", "selectedReviewVideoPath", "selectedPreviewVideoPath")) {
        if (-not [string]::IsNullOrWhiteSpace($ReviewVideoPath)) {
            $record | Add-Member -NotePropertyName $propertyName -NotePropertyValue $ReviewVideoPath -Force
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($InputVideoPath)) {
        $record | Add-Member -NotePropertyName "selectedInputVideoPath" -NotePropertyValue $InputVideoPath -Force
        $record | Add-Member -NotePropertyName "inputVideoPath" -NotePropertyValue $InputVideoPath -Force
    }
    if (-not [string]::IsNullOrWhiteSpace($InputSourceVideoPath)) {
        $record | Add-Member -NotePropertyName "selectedInputSourceVideoPath" `
            -NotePropertyValue $InputSourceVideoPath -Force
    }
    foreach ($propertyName in @("previewHtmlPath", "selectedPreviewHtmlPath")) {
        if (-not [string]::IsNullOrWhiteSpace($PreviewHtmlPath)) {
            $record | Add-Member -NotePropertyName $propertyName -NotePropertyValue $PreviewHtmlPath -Force
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($InteractivePreviewHtmlPath)) {
        $record | Add-Member -NotePropertyName "sourcePreviewHtmlPath" `
            -NotePropertyValue $InteractivePreviewHtmlPath -Force
    }
    $manifestCopy = Join-Path $AuditOutputDirectory "processing_evidence/manifest.json"
    if (Test-Path -LiteralPath $manifestCopy -PathType Leaf) {
        $record | Add-Member -NotePropertyName "manifestPath" -NotePropertyValue $manifestCopy -Force
    }

    $ranking = Get-ObjectProperty -Object $record -Name "ranking"
    $rankingPayload = Get-ObjectProperty -Object $ranking -Name "payload"
    $finalValidation = Get-ObjectProperty -Object $rankingPayload -Name "finalOutputValidation"
    $renderEvidence = Get-ObjectProperty -Object $finalValidation -Name "renderEvidence"
    if ($null -eq $renderEvidence) {
        throw "Selected option $OptionIndex has no final render evidence to retain."
    }
    $renderEvidence | Add-Member -NotePropertyName "contactSheetPaths" `
        -NotePropertyValue @($ContactSheetPaths) -Force

    if ($selectedIndex -eq 0) {
        if ($null -eq $selection.selected) {
            throw "The copied selection manifest has no primary selected artifact."
        }
        $selection.selected = $record
        if (-not [string]::IsNullOrWhiteSpace($PreviewHtmlPath)) {
            $selection.selectedPreviewHtmlPath = $PreviewHtmlPath
        }
    }
    Write-AtomicJsonDocument -Path $SelectionManifestPath -InputObject $selection -Depth 100
}

function Get-WearSkeletonIdentity {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Cannot identify missing Wear skeleton: $Path"
    }
    $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
    $frames = Get-ObjectProperty -Object $payload -Name "frames"
    return [ordered]@{
        sha256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
        frameCount = @($frames).Count
    }
}

function Add-StagedWaveTimelineOutcome {
    param(
        [Parameter(Mandatory = $true)]
        [object]$WorkItem,
        [Parameter(Mandatory = $true)]
        [object]$WaveState
    )

    $artifactLifecycle = Get-ObjectProperty -Object $WaveState -Name 'artifactLifecycle'
    $artifactState = "$(Get-ObjectProperty -Object $artifactLifecycle -Name 'state')"
    if ($artifactState -eq "accepted") {
        Add-SchedulerTimelineItemEvent -WorkItem $WorkItem -MarkAccepted -FinalStatus "accepted"
    } elseif ($artifactState -eq "manual_review") {
        Add-SchedulerTimelineItemEvent -WorkItem $WorkItem -FinalStatus "needs_manual_review"
    } else {
        Add-SchedulerTimelineItemEvent -WorkItem $WorkItem -FinalStatus "unverified_completion"
    }
}

function ConvertTo-CanonicalArtifactStateJson {
    param([object]$Value)

    if ($null -eq $Value) {
        return "null"
    }
    if ($Value -is [System.Collections.IDictionary]) {
        $properties = @()
        foreach ($key in @($Value.Keys | Sort-Object -CaseSensitive)) {
            $keyJson = ConvertTo-Json -InputObject ([string]$key) -Compress
            $valueJson = ConvertTo-CanonicalArtifactStateJson -Value $Value[$key]
            $properties += "${keyJson}:$valueJson"
        }
        return "{$($properties -join ',')}"
    }
    if ($Value -is [System.Management.Automation.PSCustomObject]) {
        $properties = @()
        foreach ($property in @($Value.PSObject.Properties | Sort-Object -Property Name -CaseSensitive)) {
            $keyJson = ConvertTo-Json -InputObject ([string]$property.Name) -Compress
            $valueJson = ConvertTo-CanonicalArtifactStateJson -Value $property.Value
            $properties += "${keyJson}:$valueJson"
        }
        return "{$($properties -join ',')}"
    }
    if ($Value -is [array]) {
        $items = @()
        foreach ($item in $Value) {
            $items += (ConvertTo-CanonicalArtifactStateJson -Value $item)
        }
        return "[$($items -join ',')]"
    }
    return [string](ConvertTo-Json -InputObject $Value -Compress -Depth 100)
}

function Assert-PersistedMovementArtifactState {
    param(
        [object]$SelectionEntry,
        [switch]$ManualReviewFallback
    )

    $artifactState = Get-ObjectProperty -Object $SelectionEntry -Name "artifactState"
    if ($null -eq $artifactState) {
        throw "Selected movement is missing its persisted artifact state."
    }
    $stateJson = ConvertTo-Json -InputObject $artifactState -Compress -Depth 100
    $validationCode = "import json,sys; from exercise_motion_pkg.artifact_state import validate_artifact_state; state=validate_artifact_state(json.loads(sys.stdin.buffer.read().decode('utf-8'))); print(json.dumps({key:state.get(key) for key in ('artifactClass','terminal','lineageComplete','requiredClass','history','selectionEvidence')},separators=(',',':')))"
    $validationOutput = @(Invoke-PythonModule -Arguments @(
        "-c",
        $validationCode
    ) -StandardInputText $stateJson)
    $validationJson = ($validationOutput -join [Environment]::NewLine).Trim()
    if ([string]::IsNullOrWhiteSpace($validationJson)) {
        throw "Python artifact state validator returned no movement state."
    }
    $validatedState = $validationJson | ConvertFrom-ReconstructionJson -ErrorAction Stop
    $entryArtifactClass = [string](Get-ObjectProperty -Object $SelectionEntry -Name "artifactClass")
    if ([string]$validatedState.artifactClass -ne $entryArtifactClass) {
        throw "Selected movement artifact class differs from its persisted state."
    }
    if (-not $ManualReviewFallback -and -not [bool]$validatedState.terminal) {
        throw "Selected artifact class '$($validatedState.artifactClass)' is not terminal for its movement contract."
    }
    return [ordered]@{
        artifactClass = [string]$validatedState.artifactClass
        terminal = [bool]$validatedState.terminal
        lineageComplete = $validatedState.lineageComplete
        requiredClass = $validatedState.requiredClass
        history = @($validatedState.history)
        selectionEvidence = $validatedState.selectionEvidence
    }
}

function New-PackagedArtifactState {
    param(
        [object]$MovementState,
        [string]$PackageClass
    )

    $builderMovementState = [ordered]@{
        schemaVersion = 1
        artifactClass = $MovementState.artifactClass
        requiredClass = $MovementState.requiredClass
        terminal = $MovementState.terminal
        lineageComplete = $MovementState.lineageComplete
        history = @($MovementState.history)
        selectionEvidence = $MovementState.selectionEvidence
    }
    $movementStateJson = ConvertTo-Json -InputObject $builderMovementState -Compress -Depth 100
    $builderCode = "import json,sys; from exercise_motion_pkg.artifact_state import build_packaged_artifact_state; print(json.dumps(build_packaged_artifact_state(json.loads(sys.stdin.buffer.read().decode('utf-8')),package_class=sys.argv[1]),separators=(',',':')))"
    $builderOutput = @(Invoke-PythonModule -Arguments @(
        "-c",
        $builderCode,
        $PackageClass
    ) -StandardInputText $movementStateJson)
    $builderJson = ($builderOutput -join [Environment]::NewLine).Trim()
    if ([string]::IsNullOrWhiteSpace($builderJson)) {
        throw "Python artifact state builder returned no packaged state."
    }
    return ($builderJson | ConvertFrom-ReconstructionJson -ErrorAction Stop)
}

function Assert-SelectedSkeletonReviewParity {
    param(
        [object]$SelectionEntry,
        [string]$SourcePath,
        [string]$PackagedPath,
        [switch]$ManualReviewFallback
    )

    $movementState = Assert-PersistedMovementArtifactState -SelectionEntry $SelectionEntry -ManualReviewFallback:$ManualReviewFallback
    $artifactClass = $movementState.artifactClass
    $artifactHistory = $movementState.history

    $sourcePayload = Get-Content -LiteralPath $SourcePath -Raw | ConvertFrom-ReconstructionJson
    $embeddedArtifactState = Get-ObjectProperty -Object $sourcePayload -Name "artifactState"
    if ($null -eq $embeddedArtifactState) {
        throw "Selected skeleton is missing its persisted artifact state."
    }
    $artifactStateValidationCode = "import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from exercise_motion_pkg.artifact_state import validate_artifact_state; payload=json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')); validate_artifact_state(payload.get('artifactState'),movement_payload=payload)"
    Invoke-PythonModule -Arguments @(
        "-c",
        $artifactStateValidationCode,
        $repoRoot,
        $SourcePath
    )
    $manifestStateJson = ConvertTo-CanonicalArtifactStateJson -Value (Get-ObjectProperty -Object $SelectionEntry -Name "artifactState")
    $embeddedStateJson = ConvertTo-CanonicalArtifactStateJson -Value $embeddedArtifactState
    if ($manifestStateJson -cne $embeddedStateJson) {
        throw "Selected skeleton artifact state differs from the validated selection manifest state."
    }

    $ranking = Get-ObjectProperty -Object $SelectionEntry -Name "ranking"
    $rankingPayload = Get-ObjectProperty -Object $ranking -Name "payload"
    $finalValidation = Get-ObjectProperty -Object $rankingPayload -Name "finalOutputValidation"
    $renderEvidence = Get-ObjectProperty -Object $finalValidation -Name "renderEvidence"
    $renderedIdentity = Get-ObjectProperty -Object $renderEvidence -Name "skeletonIdentity"
    $reviewWindow = Get-ObjectProperty -Object $renderEvidence -Name "reviewWindow"
    $expectedHash = Get-ObjectProperty -Object $renderedIdentity -Name "sha256"
    if ([string]::IsNullOrWhiteSpace([string]$expectedHash)) {
        if ($ManualReviewFallback) {
            return [ordered]@{
                verified = $false
                reason = "review_identity_unavailable"
                artifactClass = $artifactClass
                artifactHistory = $artifactHistory
                requiredClass = $movementState.requiredClass
                parentTerminal = $movementState.terminal
                selectionEvidence = $movementState.selectionEvidence
            }
        }
        throw "Selected movement has no final-validation skeleton identity."
    }
    if (-not $ManualReviewFallback) {
        $classGate = Get-ObjectProperty -Object $finalValidation -Name "artifactClassGate"
        if ($null -eq $classGate -or (
            (Get-ObjectProperty -Object $classGate -Name "passed") -ne $true -or
            [string](Get-ObjectProperty -Object $classGate -Name "artifactClass") -ne $artifactClass
        )) {
            throw "Final validation did not approve the selected artifact class."
        }
        if ($null -eq $reviewWindow) {
            throw "Final validation has no persisted review window for the selected movement."
        }
    }
    if ($null -ne $reviewWindow) {
        $reviewFrameCount = Get-ObjectProperty -Object $reviewWindow -Name "frameCount"
        $reviewFrameIndices = Get-ObjectProperty -Object $reviewWindow -Name "frameIndices"
        $reviewSelection = Get-ObjectProperty -Object $reviewWindow -Name "selection"
        if ($null -eq $reviewFrameCount -or
            $null -eq $reviewFrameIndices -or @($reviewFrameIndices).Count -eq 0 -or
            [string](Get-ObjectProperty -Object $reviewSelection -Name "artifactClass") -ne $artifactClass) {
            throw "Final render review window is incomplete or names a different artifact class."
        }
        foreach ($frameIndex in @($reviewFrameIndices)) {
            if ([long]$frameIndex -lt 0 -or [long]$frameIndex -ge [long]$reviewFrameCount) {
                throw "Final render review window contains a frame outside the selected skeleton."
            }
        }
        if ($artifactClass -eq "cyclic_rebake" -or $artifactClass -eq "bounded_movement_rebake") {
            $selectionEvidence = $movementState.selectionEvidence
            $selectedLineage = if ($artifactClass -eq "cyclic_rebake") {
                Get-ObjectProperty -Object $selectionEvidence -Name "cycleSelection"
            } else {
                Get-ObjectProperty -Object $selectionEvidence -Name "boundedMovementSelection"
            }
            $expectedSelectionId = [string](Get-ObjectProperty -Object $selectedLineage -Name "selectionId")
            $expectedInterval = Get-ObjectProperty -Object $selectedLineage -Name "interval"
            $reviewedSelectionId = [string](Get-ObjectProperty -Object $reviewSelection -Name "selectionId")
            $reviewedInterval = Get-ObjectProperty -Object $reviewSelection -Name "interval"
            if ($expectedSelectionId -ne $reviewedSelectionId -or $null -eq $reviewedInterval) {
                throw "Final render review window does not identify the selected source interval."
            }
            foreach ($field in @("type", "startFrame", "endFrame", "startTimeSec", "endTimeSec", "durationSec")) {
                $expectedValue = Get-ObjectProperty -Object $expectedInterval -Name $field
                $reviewedValue = Get-ObjectProperty -Object $reviewedInterval -Name $field
                $mismatch = $null -eq $expectedValue -or $null -eq $reviewedValue
                if (-not $mismatch -and $field -eq "type") {
                    $mismatch = [string]$expectedValue -ne [string]$reviewedValue
                } elseif (-not $mismatch -and $field -match "Frame$") {
                    $mismatch = [long]$expectedValue -ne [long]$reviewedValue
                } elseif (-not $mismatch) {
                    $mismatch = [math]::Abs([double]$expectedValue - [double]$reviewedValue) -gt 0.000001
                }
                if ($mismatch) {
                    throw "Final render review interval differs from the artifact selection evidence."
                }
            }
        }
    }

    $sourceIdentity = Get-WearSkeletonIdentity -Path $SourcePath
    $packagedIdentity = Get-WearSkeletonIdentity -Path $PackagedPath
    $expectedFrameCount = Get-ObjectProperty -Object $renderedIdentity -Name "frameCount"
    if (
        $sourceIdentity.sha256 -ne [string]$expectedHash -or
        $packagedIdentity.sha256 -ne $sourceIdentity.sha256 -or
        ($null -ne $expectedFrameCount -and [int]$expectedFrameCount -ne [int]$packagedIdentity.frameCount)
    ) {
        throw "Packaged Wear skeleton does not match the skeleton reviewed by final validation."
    }
    if ($null -ne $reviewWindow -and [int]$reviewWindow.frameCount -ne [int]$packagedIdentity.frameCount) {
        throw "Final render review window frame count differs from the packaged skeleton."
    }
    return [ordered]@{
        verified = $true
        artifactClass = $artifactClass
        artifactHistory = $artifactHistory
        requiredClass = $movementState.requiredClass
        parentTerminal = $movementState.terminal
        selectionEvidence = $movementState.selectionEvidence
        sha256 = $packagedIdentity.sha256
        frameCount = $packagedIdentity.frameCount
    }
}

function Write-AtomicJsonDocument {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][object]$InputObject,
        [int]$Depth = 100
    )

    $fullPath = [System.IO.Path]::GetFullPath($Path)
    $parentPath = Split-Path -Parent $fullPath
    [System.IO.Directory]::CreateDirectory($parentPath) | Out-Null
    $temporaryPath = Join-Path $parentPath (".{0}.{1}.{2}.tmp" -f `
        [System.IO.Path]::GetFileName($fullPath), $PID, [guid]::NewGuid().ToString("N"))
    try {
        $json = ConvertTo-Json -InputObject $InputObject -Depth $Depth
        [System.IO.File]::WriteAllText(
            $temporaryPath,
            $json + [Environment]::NewLine,
            [System.Text.UTF8Encoding]::new($false)
        )
        # Windows readers may briefly deny replacement while opening the manifest.
        foreach ($attempt in 1..5) {
            try {
                [System.IO.File]::Move($temporaryPath, $fullPath, $true)
                break
            } catch {
                $cause = $_.Exception.GetBaseException()
                if ($attempt -eq 5 -or ($cause -isnot [System.IO.IOException] -and
                        $cause -isnot [System.UnauthorizedAccessException])) { throw }
                Start-Sleep -Milliseconds (50 * $attempt)
            }
        }
    } finally {
        if (Test-Path -LiteralPath $temporaryPath -PathType Leaf) {
            Remove-Item -LiteralPath $temporaryPath -Force
        }
    }
}

function Record-PackagedSkeletonReviewParity {
    param(
        [string]$SelectionManifestPath,
        [int]$OptionIndex,
        [string]$PackagedPath,
        [object]$Parity,
        [switch]$ManualReviewFallback
    )

    if ([string]::IsNullOrWhiteSpace($SelectionManifestPath) -or
        -not (Test-Path -LiteralPath $SelectionManifestPath -PathType Leaf)) {
        throw "Copied selection manifest is missing; cannot persist packaged skeleton identity."
    }
    $selection = Get-Content -LiteralPath $SelectionManifestPath -Raw | ConvertFrom-ReconstructionJson
    if ($ManualReviewFallback) {
        $record = Get-ObjectProperty -Object $selection -Name "manualReviewFallback"
        if ($null -eq $record) {
            throw "Manual-review fallback is missing from the copied selection manifest."
        }
        if ((Get-ObjectProperty -Object $selection -Name "selectionStatus") -ne "needs_manual_review" -or
            (Get-ObjectProperty -Object $record -Name "selectionStatus") -ne "needs_manual_review") {
            throw "Manual-review package must retain the needs_manual_review status."
        }
        $movementState = Assert-PersistedMovementArtifactState -SelectionEntry $record -ManualReviewFallback
        if ($movementState.artifactClass -ne $Parity.artifactClass -or
            [string]::Join("|", @($movementState.history)) -ne [string]::Join("|", @($Parity.artifactHistory))) {
            throw "Manual-review package parent state differs from its validated artifact state."
        }
        $packageState = New-PackagedArtifactState -MovementState $movementState -PackageClass "manual_review_package"
        $record | Add-Member -NotePropertyName "packagedWearSkeletonPath" -NotePropertyValue $PackagedPath -Force
        $record | Add-Member -NotePropertyName "packagedSkeletonReviewParity" -NotePropertyValue $Parity -Force
        $record | Add-Member -NotePropertyName "packagedArtifactClass" -NotePropertyValue "manual_review_package" -Force
        $record | Add-Member -NotePropertyName "packagedArtifactState" -NotePropertyValue $packageState -Force
        Write-AtomicJsonDocument -Path $SelectionManifestPath -InputObject $selection -Depth 100
        return
    }
    $selectedIndex = $OptionIndex - 1
    $selectedResult = @($selection.selectedResults | Where-Object {
        [int](Get-ObjectProperty -Object $_ -Name "selectedResultIndex") -eq $selectedIndex
    } | Select-Object -First 1)
    if ($selectedResult.Count -eq 0) {
        throw "Selected option $OptionIndex is missing from the copied selection manifest."
    }
    $record = $selectedResult[0]
    if ((Get-ObjectProperty -Object $selection -Name "selectionStatus") -ne "selected") {
        throw "Accepted package does not have selected manifest status."
    }
    $movementState = Assert-PersistedMovementArtifactState -SelectionEntry $record
    if ($movementState.artifactClass -ne $Parity.artifactClass -or
        [string]::Join("|", @($movementState.history)) -ne [string]::Join("|", @($Parity.artifactHistory))) {
        throw "Accepted package parent state differs from its validated artifact state."
    }
    $packageState = New-PackagedArtifactState -MovementState $movementState -PackageClass "packaged_movement"
    $record | Add-Member -NotePropertyName "packagedWearSkeletonPath" -NotePropertyValue $PackagedPath -Force
    $record | Add-Member -NotePropertyName "packagedSkeletonReviewParity" -NotePropertyValue $Parity -Force
    $record | Add-Member -NotePropertyName "packagedArtifactClass" -NotePropertyValue "packaged_movement" -Force
    $record | Add-Member -NotePropertyName "packagedArtifactState" -NotePropertyValue $packageState -Force
    if ($selectedIndex -eq 0 -and $null -ne $selection.selected) {
        $selection.selected | Add-Member -NotePropertyName "packagedWearSkeletonPath" -NotePropertyValue $PackagedPath -Force
        $selection.selected | Add-Member -NotePropertyName "packagedSkeletonReviewParity" -NotePropertyValue $Parity -Force
        $selection.selected | Add-Member -NotePropertyName "packagedArtifactClass" -NotePropertyValue "packaged_movement" -Force
        $selection.selected | Add-Member -NotePropertyName "packagedArtifactState" -NotePropertyValue $record.packagedArtifactState -Force
    }
    Write-AtomicJsonDocument -Path $SelectionManifestPath -InputObject $selection -Depth 100
}

function Write-PublishedSelectionAcceptanceMarker {
    param(
        [object]$WorkItem,
        [string]$SelectedOutputDir,
        [string]$SelectionManifestPath
    )

    # Newly accepted keeps already passed current pipeline gates. Replace any
    # stale library-revalidation marker so resume reuse matches the published
    # selection instead of an older invalid verdict.
    if (
        [string]::IsNullOrWhiteSpace($SelectedOutputDir) -or
        [string]::IsNullOrWhiteSpace($SelectionManifestPath) -or
        -not (Test-Path -LiteralPath $SelectionManifestPath)
    ) {
        return
    }
    New-Item -ItemType Directory -Force -Path $SelectedOutputDir | Out-Null
    $markerPath = Join-Path $SelectedOutputDir "revalidation.json"
    $marker = [ordered]@{
        schemaVersion = 1
        selectionValidationPolicyVersion = [int]$SelectionValidationPolicyVersion
        sourceSelectionPolicyVersion = [int]$SourceSelectionPolicyVersion
        retainedSelectedArtifactFallbackVersion = [int]$RetainedSelectedRevalidationVersion
        validatedAt = (Get-Date).ToUniversalTime().ToString("o")
        exerciseId = "$($WorkItem.exerciseId)"
        exerciseName = "$($WorkItem.exerciseName)"
        status = "valid"
        reasons = @()
        retryable = $false
        selectedManifestSha256 = (Get-FileHash -LiteralPath $SelectionManifestPath -Algorithm SHA256).Hash
        publishedBy = "workout_plan_selected_output"
    }
    Write-AtomicJsonDocument -Path $markerPath -InputObject $marker -Depth 6
}

function Copy-SelectedPreviewRuntimeAssets {
    param(
        [string]$SourcePreviewHtmlPath,
        [string]$DestinationDirectory
    )
    if ([string]::IsNullOrWhiteSpace($SourcePreviewHtmlPath)) {
        return
    }
    $sourceDirectory = Split-Path -Parent $SourcePreviewHtmlPath
    if ([string]::IsNullOrWhiteSpace($sourceDirectory) -or -not (Test-Path -LiteralPath $sourceDirectory)) {
        return
    }
    foreach ($asset in @(Get-ChildItem -LiteralPath $sourceDirectory -Filter "three.module.*.js" -File -ErrorAction SilentlyContinue)) {
        Copy-SelectedFile `
            -SourcePath $asset.FullName `
            -DestinationDirectory $DestinationDirectory `
            -DestinationFileName $asset.Name | Out-Null
    }
}

function Copy-SelectedSourceAuditEvidence {
    param(
        [string]$CandidateWorkspace,
        [string]$DestinationDirectory
    )
    if ([string]::IsNullOrWhiteSpace($CandidateWorkspace)) {
        return $null
    }

    # Keep the small joint stages and timing provenance even when no source
    # phase cache exists. Final approval can be overturned by later audits.
    $processingEvidenceDirectory = Join-Path $DestinationDirectory "processing_evidence"
    foreach ($relativePath in @("raw/motion.raw.json", "cleaned/motion.cleaned.json", "manifest.json", "generation_checkpoint.json")) {
        $processingSourcePath = Join-Path $CandidateWorkspace $relativePath
        if (Test-Path -LiteralPath $processingSourcePath -PathType Leaf) {
            New-Item -ItemType Directory -Force -Path $processingEvidenceDirectory | Out-Null
            Copy-SelectedFile -SourcePath $processingSourcePath -DestinationDirectory $processingEvidenceDirectory -DestinationFileName (Split-Path -Leaf $relativePath) | Out-Null
        }
    }

    $sourceDirectory = Join-Path $CandidateWorkspace "segment_detection"
    $sourceValidationPath = Join-Path $sourceDirectory "exact_source_phase_validation.json"
    $sourceSelectionPath = Join-Path $sourceDirectory "segment_selection.json"
    $sourcePosePath = Join-Path $sourceDirectory "exact_source_pose_reference.json"
    $sourceSelection = $null
    if (Test-Path -LiteralPath $sourceSelectionPath -PathType Leaf) {
        try {
            $sourceSelection = Get-Content -LiteralPath $sourceSelectionPath -Raw | ConvertFrom-ReconstructionJson
        } catch {
            $sourceSelection = $null
        }
    }
    $embeddedValidation = Get-ObjectProperty -Object $sourceSelection -Name "exactSourcePhaseValidation"
    $sourcePosePathValue = [string](Get-ObjectProperty -Object $embeddedValidation -Name "sourcePoseReferencePath")
    if (-not (Test-Path -LiteralPath $sourcePosePath -PathType Leaf) -and
        -not [string]::IsNullOrWhiteSpace($sourcePosePathValue) -and
        (Test-Path -LiteralPath $sourcePosePathValue -PathType Leaf)) {
        $sourcePosePath = $sourcePosePathValue
    }
    $hasValidationFile = Test-Path -LiteralPath $sourceValidationPath -PathType Leaf
    if (-not $hasValidationFile -and $null -eq $embeddedValidation) {
        return $null
    }
    if (-not (Test-Path -LiteralPath $sourcePosePath -PathType Leaf)) {
        return $null
    }

    $destinationAuditDirectory = Join-Path $DestinationDirectory "segment_detection"
    New-Item -ItemType Directory -Force -Path $destinationAuditDirectory | Out-Null
    $destinationPosePath = Copy-SelectedFile `
        -SourcePath (Join-Path $sourceDirectory "exact_source_pose_reference.json") `
        -DestinationDirectory $destinationAuditDirectory `
        -DestinationFileName "exact_source_pose_reference.json"
    $destinationValidationPath = $null
    if ($hasValidationFile) {
        $destinationValidationPath = Copy-SelectedFile `
            -SourcePath $sourceValidationPath `
            -DestinationDirectory $destinationAuditDirectory `
            -DestinationFileName "exact_source_phase_validation.json"
    } else {
        $destinationValidationPath = Join-Path $destinationAuditDirectory "exact_source_phase_validation.json"
        $cacheKey = Get-ObjectProperty -Object $embeddedValidation -Name "cacheKey"
        $validationRecord = [ordered]@{
            cacheKey = $cacheKey
            metrics = $embeddedValidation
            retainedFromSegmentSelection = $true
        }
        Write-AtomicJsonDocument -Path $destinationValidationPath -InputObject $validationRecord -Depth 100
    }
    $destinationSelectionPath = $null
    if (Test-Path -LiteralPath $sourceSelectionPath -PathType Leaf) {
        $destinationSelectionPath = Copy-SelectedFile `
            -SourcePath $sourceSelectionPath `
            -DestinationDirectory $destinationAuditDirectory `
            -DestinationFileName "segment_selection.json"
    }

    if ($destinationPosePath -and $destinationValidationPath) {
        try {
            $validation = Get-Content -LiteralPath $destinationValidationPath -Raw | ConvertFrom-ReconstructionJson
            if ($validation.metrics) {
                $validation.metrics.sourcePoseReferencePath = [System.IO.Path]::GetFullPath($destinationPosePath)
                Write-AtomicJsonDocument -Path $destinationValidationPath -InputObject $validation -Depth 100
            }
            if ($destinationSelectionPath) {
                $selection = Get-Content -LiteralPath $destinationSelectionPath -Raw | ConvertFrom-ReconstructionJson
                if ($selection.exactSourcePhaseValidation -and $selection.exactSourcePhaseValidation.metrics) {
                    $selection.exactSourcePhaseValidation.metrics.sourcePoseReferencePath = [System.IO.Path]::GetFullPath($destinationPosePath)
                    Write-AtomicJsonDocument -Path $destinationSelectionPath -InputObject $selection -Depth 100
                } elseif ($selection.exactSourcePhaseValidation) {
                    $selection.exactSourcePhaseValidation.sourcePoseReferencePath = [System.IO.Path]::GetFullPath($destinationPosePath)
                    Write-AtomicJsonDocument -Path $destinationSelectionPath -InputObject $selection -Depth 100
                }
            }
        } catch {
            Write-Warning "Could not rewrite retained source-audit paths for '$CandidateWorkspace': $($_.Exception.Message)"
        }
    }
    return $destinationAuditDirectory
}

function Convert-SelectedSourceVideoToWebm {
    param(
        [string]$SourcePath,
        [string]$DestinationDirectory,
        [string]$DestinationFileName
    )
    if ([string]::IsNullOrWhiteSpace($SourcePath) -or -not (Test-Path -LiteralPath $SourcePath)) {
        return $null
    }
    New-Item -ItemType Directory -Force -Path $DestinationDirectory | Out-Null
    $destinationPath = Join-Path $DestinationDirectory $DestinationFileName
    $pythonArgs = @(
        "-m", "exercise_motion_pkg.cli",
        "convert-video-webm",
        "--video-path", $SourcePath,
        "--out-video", $destinationPath
    )
    & $PythonCommand @pythonArgs *> $null
    if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $destinationPath)) {
        return $destinationPath
    }
    if (Test-Path -LiteralPath $destinationPath) {
        Remove-Item -LiteralPath $destinationPath -Force
    }
    return $null
}

function ConvertTo-HtmlAttribute {
    param([string]$Value)
    if ([string]::IsNullOrWhiteSpace($Value)) {
        return ""
    }
    return [System.Net.WebUtility]::HtmlEncode($Value)
}

function ConvertTo-UrlComponent {
    param([string]$Value)
    if ($null -eq $Value) {
        return ""
    }
    return [System.Uri]::EscapeDataString($Value)
}

function ConvertTo-SelectedPreviewOptionsJson {
    param(
        [object]$Options,
        [string]$WearSkeletonPath
    )

    $previewOptions = [ordered]@{}
    if ($Options -is [System.Collections.IDictionary]) {
        foreach ($key in $Options.Keys) {
            $previewOptions[[string]$key] = $Options[$key]
        }
    } elseif ($null -ne $Options) {
        foreach ($property in @($Options.PSObject.Properties)) {
            if ($property.MemberType -in @("NoteProperty", "Property", "AliasProperty")) {
                $previewOptions[$property.Name] = $property.Value
            }
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($WearSkeletonPath) -and (Test-Path -LiteralPath $WearSkeletonPath)) {
        try {
            $skeletonPayload = Get-Content -Raw -LiteralPath $WearSkeletonPath | ConvertFrom-ReconstructionJson
            $selectedPreviewSettings = Get-ObjectProperty -Object $skeletonPayload -Name "selectedPreviewSettings"
            $wearDisplay = Get-ObjectProperty -Object $skeletonPayload -Name "wearDisplay"
            $cameraYawDegrees = Get-OptionalDouble -Value (
                Get-ObjectProperty -Object $selectedPreviewSettings -Name "cameraYawDegrees"
            )
            if ($null -eq $cameraYawDegrees) {
                $cameraYawDegrees = Get-OptionalDouble -Value (
                    Get-ObjectProperty -Object $wearDisplay -Name "viewYawDegrees"
                )
            }
            $cameraPitchDegrees = Get-OptionalDouble -Value (
                Get-ObjectProperty -Object $selectedPreviewSettings -Name "cameraPitchDegrees"
            )
            if ($null -eq $cameraPitchDegrees) {
                $cameraPitchDegrees = Get-OptionalDouble -Value (
                    Get-ObjectProperty -Object $wearDisplay -Name "viewPitchDegrees"
                )
            }
            if ($null -ne $cameraYawDegrees) {
                $previewOptions["cameraYawDegrees"] = $cameraYawDegrees
            }
            if ($null -ne $cameraPitchDegrees) {
                $previewOptions["cameraPitchDegrees"] = $cameraPitchDegrees
            }
        } catch {
            Write-Warning "Could not read selected preview camera settings from $WearSkeletonPath; preserving the recorded option values."
        }
    }
    return ($previewOptions | ConvertTo-Json -Depth 32 -Compress)
}

function Write-SelectedPreviewHtml {
    param(
        [string]$DestinationPath,
        [string]$ExerciseName,
        [int]$OptionIndex,
        [string]$PreviewVideoPath,
        [string]$InputVideoPath,
        [string]$InputVideoWebmPath,
        [string]$WearSkeletonPath,
        [string]$InteractivePreviewPath,
        [double]$StartSeconds = 0.0,
        [double]$EndSeconds = 0.0,
        [string]$SettingsOptionsJson = "{}"
    )

    if ([string]::IsNullOrWhiteSpace($DestinationPath)) {
        return $null
    }

    $destinationDirectory = Split-Path -Parent $DestinationPath
    New-Item -ItemType Directory -Force -Path $destinationDirectory | Out-Null
    $titleText = if ($OptionIndex -gt 1) { "$ExerciseName - Option $OptionIndex" } else { $ExerciseName }
    $title = ConvertTo-HtmlAttribute $titleText
    $previewFile = if (-not [string]::IsNullOrWhiteSpace($PreviewVideoPath)) { ConvertTo-HtmlAttribute ([System.IO.Path]::GetFileName($PreviewVideoPath)) } else { "" }
    $inputFile = if (-not [string]::IsNullOrWhiteSpace($InputVideoPath)) { ConvertTo-HtmlAttribute ([System.IO.Path]::GetFileName($InputVideoPath)) } else { "" }
    $inputWebmFile = if (-not [string]::IsNullOrWhiteSpace($InputVideoWebmPath)) { ConvertTo-HtmlAttribute ([System.IO.Path]::GetFileName($InputVideoWebmPath)) } else { "" }
    $skeletonFile = if (-not [string]::IsNullOrWhiteSpace($WearSkeletonPath)) { ConvertTo-HtmlAttribute ([System.IO.Path]::GetFileName($WearSkeletonPath)) } else { "" }
    $interactiveFile = if (-not [string]::IsNullOrWhiteSpace($InteractivePreviewPath)) { [System.IO.Path]::GetFileName($InteractivePreviewPath) } else { "" }
    $culture = [System.Globalization.CultureInfo]::InvariantCulture
    $optionsJson = if (-not [string]::IsNullOrWhiteSpace($SettingsOptionsJson)) { $SettingsOptionsJson } else { "{}" }
    $interactiveHref = ""
    if (-not [string]::IsNullOrWhiteSpace($interactiveFile)) {
        $queryParts = @(
            "startSeconds=$([System.Uri]::EscapeDataString(([double]$StartSeconds).ToString("0.000000", $culture)))",
            "endSeconds=$([System.Uri]::EscapeDataString(([double]$EndSeconds).ToString("0.000000", $culture)))",
            "options=$(ConvertTo-UrlComponent $optionsJson)"
        )
        $interactiveHref = "{0}?{1}" -f (ConvertTo-HtmlAttribute $interactiveFile), ($queryParts -join "&amp;")
    }

    $interactiveSection = if ($interactiveHref) {
@"
        <section>
            <h2>Interactive selected preview</h2>
            <iframe src="$interactiveHref" title="$title"></iframe>
            <p><a href="$interactiveHref">Open interactive preview</a></p>
        </section>
"@
    } else {
@"
        <section>
            <h2>Interactive selected preview</h2>
            <p>No interactive selected preview was copied.</p>
        </section>
"@
    }

    $previewSection = if ($previewFile) {
@"
        <section>
            <h2>Selected preview</h2>
            <video controls preload="metadata" src="$previewFile"></video>
            <p><a href="$previewFile">Open preview video</a></p>
        </section>
"@
    } else {
@"
        <section>
            <h2>Selected preview</h2>
            <p>No selected preview video was copied.</p>
        </section>
"@
    }
    $inputVideoSources = ""
    if ($inputWebmFile) {
        $inputVideoSources += "                <source src=""$inputWebmFile"" type=""video/webm"">`n"
    }
    if ($inputFile) {
        $inputVideoSources += "                <source src=""$inputFile"" type=""video/mp4"">`n"
    }
    $inputLinkFile = if ($inputWebmFile) { $inputWebmFile } else { $inputFile }
    $inputFallbackLink = if ($inputWebmFile -and $inputFile) {
@"
            <p><a href="$inputFile">Open selected source mp4</a></p>
"@
    } else {
        ""
    }
    $inputSection = if ($inputVideoSources) {
@"
        <section>
            <h2>Selected source</h2>
            <video controls preload="metadata">
$inputVideoSources            </video>
            <p><a href="$inputLinkFile">Open selected source video</a></p>
$inputFallbackLink
        </section>
"@
    } else {
@"
        <section>
            <h2>Selected source</h2>
            <p>No selected source video was copied.</p>
        </section>
"@
    }
    $skeletonSection = if ($skeletonFile) {
@"
        <section>
            <h2>Wear skeleton</h2>
            <p><a href="$skeletonFile">Open Wear skeleton JSON</a></p>
        </section>
"@
    } else {
        ""
    }

    $html = @"
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>$title</title>
    <style>
        body { margin: 0; padding: 24px; font-family: system-ui, sans-serif; background: #f7f7f7; color: #161616; }
        main { max-width: 1100px; margin: 0 auto; display: grid; gap: 18px; }
        h1, h2 { margin: 0 0 10px; }
        h1 { font-size: 24px; }
        h2 { font-size: 16px; }
        section { background: #fff; border: 1px solid #d9d9d9; border-radius: 8px; padding: 16px; }
        video { width: 100%; max-height: 70vh; background: #000; display: block; }
        iframe { width: 100%; height: min(72vh, 760px); min-height: 520px; background: #000; border: 1px solid #d9d9d9; display: block; }
        a { color: #0a5bd3; }
    </style>
</head>
<body>
    <main>
        <h1>$title</h1>
$interactiveSection
$previewSection
$inputSection
$skeletonSection
    </main>
</body>
</html>
"@
    Set-Content -LiteralPath $DestinationPath -Value $html -Encoding UTF8
    return $DestinationPath
}

function Get-SharedLlamaSessionDir {
    # Mirrors the Python default (exercise_motion_pkg/shared_llama_server.py):
    # explicit -SharedLlamaServerSessionDir, then a temp dir keyed on the
    # base-url port, so the supervisor and every attached process agree.
    if (-not [string]::IsNullOrWhiteSpace($SharedLlamaServerSessionDir)) {
        return $SharedLlamaServerSessionDir
    }
    $port = "default"
    try {
        $parsed = [uri]$LlamaCppBaseUrl
        if ($parsed.Port -gt 0) { $port = [string]$parsed.Port }
    } catch {
    }
    return (Join-Path ([System.IO.Path]::GetTempPath()) "myworkoutassistant-shared-llama-$port")
}

function Get-MotionProcessIdentity {
    param([Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process)
    if ($IsLinux) {
        $statPath = "/proc/$($Process.Id)/stat"
        $stat = [System.IO.File]::ReadAllText($statPath)
        $rparen = $stat.LastIndexOf(")")
        if ($rparen -lt 0) {
            throw "Malformed proc stat: $statPath"
        }
        $fields = $stat.Substring($rparen + 1).Split([char[]]@(" ", "`t", "`r", "`n"), [System.StringSplitOptions]::RemoveEmptyEntries)
        return [int64]$fields[19]
    }
    return [int64]$Process.StartTime.ToUniversalTime().ToFileTimeUtc()
}

function Get-MotionProcessIdentityState {
    param(
        [int]$ProcessId,
        [object]$ExpectedProcessIdentity
    )

    if ($ProcessId -le 0) {
        return "unknown"
    }
    $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        return "stopped"
    }
    try {
        $identity = (Get-MotionProcessIdentity -Process $process)
        if ($null -ne $ExpectedProcessIdentity -and
            $identity -ne [long]$ExpectedProcessIdentity) {
            return "stopped"
        }
        if ($process.HasExited) {
            return "stopped"
        }
        return "running"
    } catch {
        return "unknown"
    }
}

function Get-SharedLlamaLiveInflightCounters {
    param([string]$SessionDir)

    $inflightDir = Join-Path $SessionDir "in-flight"
    if (-not (Test-Path -LiteralPath $inflightDir)) {
        return @()
    }
    $live = @()
    foreach ($counterFile in @(Get-ChildItem -LiteralPath $inflightDir -Filter "*.json" -File -ErrorAction SilentlyContinue)) {
        try {
            $payload = Get-Content -LiteralPath $counterFile.FullName -Raw | ConvertFrom-ReconstructionJson
        } catch {
            continue
        }
        $ownerPid = 0
        $active = 0
        try { $ownerPid = [int]$payload.pid } catch { continue }
        try { $active = [int]$payload.activeRequests } catch { continue }
        if ($ownerPid -le 0) { continue }
        $ownerIdentity = $payload.processIdentity
        $ownerState = Get-MotionProcessIdentityState `
            -ProcessId $ownerPid `
            -ExpectedProcessIdentity $ownerIdentity
        if ($ownerState -ne "stopped" -and $active -gt 0) {
            $live += [pscustomobject]@{
                pid = $ownerPid
                processIdentity = $ownerIdentity
                identityState = $ownerState
                activeRequests = $active
            }
        }
    }
    return $live
}

function Stop-MotionProcessWithIdentity {
    param(
        [int]$ProcessId,
        [object]$ExpectedProcessIdentity,
        [int]$WaitTimeoutSeconds = 10
    )

    if ($ProcessId -le 0 -or $null -eq $ExpectedProcessIdentity) {
        return "unknown"
    }
    $process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        return "stopped"
    }
    try {
        # Reading StartTime opens this exact process handle. Kill through the
        # same Process object after verifying identity, never by PID alone.
        $identity = (Get-MotionProcessIdentity -Process $process)
        if ($identity -ne [long]$ExpectedProcessIdentity) {
            return "stopped"
        }
        if ($process.HasExited) {
            return "stopped"
        }
        $process.Kill()
        $null = $process.WaitForExit([Math]::Max(0, $WaitTimeoutSeconds) * 1000)
        if ($process.HasExited) {
            return "stopped"
        }
        return "running"
    } catch {
        try {
            if ($process.HasExited) {
                return "stopped"
            }
        } catch {
        }
        return "unknown"
    }
}

function Get-MotionServiceRuntimeState {
    param([object]$RuntimeOwner)

    if ($null -eq $RuntimeOwner) {
        return "stopped"
    }
    switch ([string]$RuntimeOwner.kind) {
        "process" {
            $processId = 0
            try { $processId = [int]$RuntimeOwner.pid } catch { return "unknown" }
            return Get-MotionProcessIdentityState `
                -ProcessId $processId `
                -ExpectedProcessIdentity $RuntimeOwner.processIdentity
        }
        "docker" {
            $identifier = [string]$RuntimeOwner.containerId
            if ([string]::IsNullOrWhiteSpace($identifier)) {
                $identifier = [string]$RuntimeOwner.containerName
            }
            if ([string]::IsNullOrWhiteSpace($identifier)) { return "unknown" }
            $selector = if ($RuntimeOwner.containerId) {
                "id=$($RuntimeOwner.containerId)"
            } else {
                "name=$($RuntimeOwner.containerName)"
            }
            for ($attempt = 0; $attempt -lt 3; $attempt += 1) {
                $running = $null
                $inspectExitCode = -1
                try {
                    $running = (Invoke-BoundedMotionDocker -Arguments @("inspect", "-f", "{{.State.Running}}", $identifier) 2>$null)
                    $inspectExitCode = $LASTEXITCODE
                } catch {
                    # Some hosts promote native nonzero exits to terminating
                    # errors. Preserve the inspect result and still run the
                    # independent list probe for auto-removed containers.
                    if ($null -ne $LASTEXITCODE) {
                        $inspectExitCode = [int]$LASTEXITCODE
                    }
                }
                if ($inspectExitCode -eq 0) {
                    $value = ([string]$running).Trim().ToLowerInvariant()
                    if ($value -eq "true") { return "running" }
                    if ($value -eq "false") { return "stopped" }
                }

                $listed = $null
                $listExitCode = -1
                try {
                    $listed = (Invoke-BoundedMotionDocker -Arguments @("ps", "--all", "--filter", $selector, "--format", "{{.ID}}") 2>$null)
                    $listExitCode = $LASTEXITCODE
                } catch {
                    if ($null -ne $LASTEXITCODE) {
                        $listExitCode = [int]$LASTEXITCODE
                    }
                }
                # RECONSTRUCTION containers use --rm. During removal, inspect and list
                # can briefly disagree; retry that transient state before
                # retaining a stale owner record as unconfirmed.
                if ($listExitCode -eq 0 -and
                    [string]::IsNullOrWhiteSpace([string]$listed)) {
                    return "stopped"
                }
                if ($attempt -lt 2) {
                    Start-Sleep -Milliseconds 150
                }
            }
            return "unknown"
        }
        default {
            return "unknown"
        }
    }
}

function Write-MotionWorkspaceLeaseOwner {
    param(
        [object]$Lease,
        [object]$RuntimeOwner,
        [string]$ServiceState,
        [switch]$ClearRuntimeOwner
    )

    if ($null -eq $Lease -or [string]::IsNullOrWhiteSpace($Lease.ownerPath)) {
        return
    }
    $owner = Get-Content -LiteralPath $Lease.ownerPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
    if ([string]$owner.ownerToken -ne [string]$Lease.ownerToken) {
        throw "Motion workspace lease ownership changed before its runtime state could be updated: $($Lease.ownerPath)"
    }
    if ($ClearRuntimeOwner) {
        $owner.PSObject.Properties.Remove("runtimeOwner")
        $owner.PSObject.Properties.Remove("serviceState")
    } else {
        $owner | Add-Member -NotePropertyName "runtimeOwner" -NotePropertyValue $RuntimeOwner -Force
        $owner | Add-Member -NotePropertyName "serviceState" -NotePropertyValue $ServiceState -Force
    }
    $temporaryPath = "$($Lease.ownerPath).$($Lease.ownerToken).tmp"
    try {
        $owner | ConvertTo-Json -Depth 12 -Compress |
            Set-Content -LiteralPath $temporaryPath -Encoding UTF8
        Move-Item -LiteralPath $temporaryPath -Destination $Lease.ownerPath -Force | Out-Null
    } finally {
        Remove-Item -LiteralPath $temporaryPath -Force -ErrorAction SilentlyContinue
    }
}

function Set-MotionServiceSessionRuntimeOwner {
    param(
        [string]$SessionDirectory,
        [object]$RuntimeOwner,
        [string]$ServiceState
    )

    $lease = $null
    if ([string]::IsNullOrWhiteSpace($SessionDirectory)) {
        $lease = $script:MotionWorkspaceLease
    } elseif ($script:MotionServiceSessionLeases.ContainsKey($SessionDirectory)) {
        $lease = $script:MotionServiceSessionLeases[$SessionDirectory]
    }
    if ($null -eq $lease) {
        return
    }
    $lease | Add-Member -NotePropertyName "runtimeOwner" -NotePropertyValue $RuntimeOwner -Force
    Write-MotionWorkspaceLeaseOwner `
        -Lease $lease `
        -RuntimeOwner $RuntimeOwner `
        -ServiceState $ServiceState
}

function Set-MotionServiceSessionState {
    param(
        [string]$SessionDirectory,
        [object]$RuntimeOwner,
        [string]$ServiceState
    )

    Set-MotionServiceSessionRuntimeOwner `
        -SessionDirectory $SessionDirectory `
        -RuntimeOwner $RuntimeOwner `
        -ServiceState $ServiceState
}

function Enter-SharedLlamaTransitionLock {
    param(
        [string]$SessionDir,
        [double]$TimeoutSeconds = 240.0
    )

    $lockPath = Join-Path $SessionDir "shared-llama-transition.lock"
    New-Item -ItemType Directory -Force -Path $SessionDir | Out-Null
    $deadline = [DateTime]::UtcNow.AddSeconds([Math]::Max(0.1, $TimeoutSeconds))
    while ($true) {
        try {
            # Python's InterProcessFileLock opens this same persistent file
            # with no sharing on Windows, so both runtimes hold one OS lease.
            return [System.IO.File]::Open(
                $lockPath,
                [System.IO.FileMode]::OpenOrCreate,
                [System.IO.FileAccess]::ReadWrite,
                [System.IO.FileShare]::None
            )
        } catch [System.IO.IOException] {
            if ([DateTime]::UtcNow -ge $deadline) {
                throw "Timed out waiting for shared llama transition lock: $lockPath"
            }
            Start-Sleep -Milliseconds 50
        }
    }
}

function Remove-StaleSharedLlamaInflightCounters {
    param([string]$SessionDir)

    $inflightDir = Join-Path $SessionDir "in-flight"
    Get-ChildItem -LiteralPath $inflightDir -Filter "*.json" -File -ErrorAction SilentlyContinue |
        ForEach-Object {
            try {
                $counter = Get-Content -LiteralPath $_.FullName -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                $counterPid = [int]$counter.pid
                $counterIdentity = [long]$counter.processIdentity
                if ($counterPid -gt 0 -and
                    (Get-MotionProcessIdentityState -ProcessId $counterPid -ExpectedProcessIdentity $counterIdentity) -eq "stopped") {
                    Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop
                }
            } catch {
                # Malformed or unverifiable counters are retained. Startup
                # cannot prove that their owners have released the GPU.
            }
        }
}

function Assert-MotionPrimaryGpuAvailable {
    if (-not $IsWindows) { return }
    $servers = @(Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue)
    if ($servers.Count -eq 0) { return }
    $samples = @(Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty CounterSamples)
    foreach ($server in $servers) {
        $resident = @($samples | Where-Object {
            $_.InstanceName -like "pid_$($server.Id)_*_phys_0" -and $_.CookedValue -gt 0
        })
        if ($resident.Count -gt 0) {
            throw "Primary GPU already contains llama-server PID $($server.Id). Stop that server or coordinate its GPU placement before resuming; concurrent model residency can spill vision inference into system RAM."
        }
    }
}

function Start-SharedLlamaServer {
    param([string]$SessionDir, [int]$StartupAttempt = 1)

    $sessionLeaseKey = Acquire-MotionServiceSessionLease `
        -SessionDirectory $SessionDir `
        -Stage "shared_llama_server"
    $transitionLock = $null
    try {
        $transitionLock = Enter-SharedLlamaTransitionLock -SessionDir $SessionDir
        if (Test-SharedLlamaExclusiveHandoffActive -SessionDir $SessionDir) {
            $null = Release-MotionServiceSessionLease -SessionDirectory $sessionLeaseKey
            Write-Host "Shared llama.cpp restart deferred for an active exclusive GPU handoff."
            return $null
        }
    New-Item -ItemType Directory -Force -Path (Join-Path $SessionDir "in-flight") | Out-Null
    # Stale markers from a previous supervisor instance must not satisfy or
    # confuse a fresh start; crashed clients leave their counters behind.
    foreach ($staleFile in @("ready.json", "heartbeat.json", "startup_error.json", "start_requested.json", "stopped.json")) {
        $path = Join-Path $SessionDir $staleFile
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Force
        }
    }
    Remove-StaleSharedLlamaInflightCounters -SessionDir $SessionDir

    $host_ = "127.0.0.1"
    $port = 8090
    try {
        $parsed = [uri]$LlamaCppBaseUrl
        if ($parsed.Host) { $host_ = $parsed.Host }
        if ($parsed.Port -gt 0) { $port = $parsed.Port }
    } catch {
    }
    # Share slot and context settings with the discovery and bake clients.
    $parallel = if ($null -ne $LlamaCppParallel) { [int]$LlamaCppParallel } else { 3 }
    $ctxSize = if ($null -ne $LlamaCppCtxSize) { [int]$LlamaCppCtxSize } else { 49152 }
    if ($useBasalt) {
        # The installed profile owns peer placement, vision and speculative decoding.
        $serverArgs = @("overlap", "--host", $host_, "--port", "$port",
            "--max-running", "$parallel", "--max-context", "$ctxSize",
            "--health-loading", "503", "--totals-file", (Join-Path $SessionDir "basalt.totals.json"))
        if ($env:EXERCISE_MOTION_BASALT_PEER_EXCLUSIVE -eq "1") {
            $serverArgs += "--peer-exclusive"
        }
    } else {
        $batchSize = if ($null -ne $LlamaCppBatchSize) { [int]$LlamaCppBatchSize } else { 1024 }
        $ubatchSize = if ($null -ne $LlamaCppUBatchSize) { [int]$LlamaCppUBatchSize } else { 512 }
        $threadsHttp = if ($null -ne $LlamaCppThreadsHttp) { [int]$LlamaCppThreadsHttp } else { 8 }
        $reasoningBudget = if ($null -ne $LlamaCppReasoningBudget) { [int]$LlamaCppReasoningBudget } else { 64 }
        $gpuLayers = if ($LlamaCppBackend -eq "cpu") { "0" } elseif ($LlamaCppFit -eq "off") { "all" } else { "auto" }
        $fitCtx = if ($null -ne $LlamaCppFitCtx) { [int]$LlamaCppFitCtx } else { $ctxSize }
        $fitTarget = if ($null -ne $LlamaCppFitTarget) { [int]$LlamaCppFitTarget } else { 2048 }
        $serverArgs = @(
            "-m", $LlamaCppModel,
            "--host", $host_, "--port", "$port",
            "--mmproj", $LlamaCppMmproj, "--mmproj-offload",
            "--parallel", "$parallel",
            "--ctx-size", "$ctxSize",
            "--batch-size", "$batchSize",
            "--ubatch-size", "$ubatchSize",
            "--flash-attn", $LlamaCppFlashAttn,
            "--cache-type-k", $LlamaCppCacheTypeK,
            "--cache-type-v", $LlamaCppCacheTypeV,
            "--fit", $LlamaCppFit, "--fit-ctx", "$fitCtx", "--fit-target", "$fitTarget",
            "--threads-http", "$threadsHttp",
            "--reasoning", "on", "--reasoning-format", "deepseek", "--reasoning-budget", "$reasoningBudget",
            "--cont-batching",
            "--gpu-layers", $gpuLayers
        )
        $isQwen4Model = $LlamaCppModel -match "Qwen4-35B-A3B"
        $splitMode = if ($env:EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE) { $env:EXERCISE_MOTION_LLAMA_CPP_SPLIT_MODE.Trim() } elseif ($IsLinux -and $isQwen4Model) { "layer" } else { "none" }
        $serverArgs += @("--split-mode", $splitMode)
        $tensorSplit = if ($env:EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT) { $env:EXERCISE_MOTION_LLAMA_CPP_TENSOR_SPLIT.Trim() } elseif ($IsLinux -and $isQwen4Model) { "11,23" } else { "" }
        if ($tensorSplit -and $splitMode -ne "none") { $serverArgs += @("--tensor-split", $tensorSplit) }
        if ($env:EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE) { $serverArgs += @("--n-cpu-moe", $env:EXERCISE_MOTION_LLAMA_CPP_N_CPU_MOE.Trim()) }
        if ($env:EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR) { $serverArgs += @("-ot", $env:EXERCISE_MOTION_LLAMA_CPP_OVERRIDE_TENSOR.Trim()) }
        if ($IsLinux -and $LlamaCppBackend -ne "cpu" -and -not ("$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE").Trim() -and -not $env:CUDA_VISIBLE_DEVICES) {
            $defaultModelDevice = if ($isQwen4Model) { "CUDA0,CUDA1" } else { "CUDA1" }
            $modelDevice = if ($null -ne $env:EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE) { $env:EXERCISE_MOTION_LLAMA_CPP_MODEL_DEVICE.Trim() } else { $defaultModelDevice }
            $mmprojDevice = if ($null -ne $env:EXERCISE_MOTION_LLAMA_CPP_MMPROJ_DEVICE) { $env:EXERCISE_MOTION_LLAMA_CPP_MMPROJ_DEVICE.Trim() } else { "CUDA0" }
            $gpuCount = @(& nvidia-smi -L 2>$null).Count
            if ($gpuCount -ge 2) {
                if ($modelDevice) { $serverArgs += @("--device", $modelDevice) }
                if ($mmprojDevice) { $serverArgs += @("--mmproj-device", $mmprojDevice) }
            }
        }
        $specType = if ($null -ne $env:EXERCISE_MOTION_LLAMA_CPP_SPEC_TYPE) { $env:EXERCISE_MOTION_LLAMA_CPP_SPEC_TYPE.Trim() }
            elseif ($IsLinux -and (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $LlamaCppServerCommand) "libggml-base.so.1") -PathType Leaf)) { "ngram-mod" } else { "" }
        if ($specType -and [string]::IsNullOrWhiteSpace($LlamaCppMtpModel)) {
            # Short ngram-mod profile: +12% aggregate throughput measured on the real vision workload.
            $serverArgs += @("--spec-type", $specType)
            if ($specType -eq "ngram-mod") {
                $serverArgs += @("--spec-ngram-mod-n-match", "12", "--spec-ngram-mod-n-min", "8", "--spec-ngram-mod-n-max", "32")
            }
        }
        if ($null -ne $LlamaCppImageMinTokens) {
            $serverArgs += @("--image-min-tokens", "$([Math]::Max(1, [int]$LlamaCppImageMinTokens))")
        }
        if ($null -ne $LlamaCppImageMaxTokens) {
            $serverArgs += @("--image-max-tokens", "$([Math]::Max(1, [int]$LlamaCppImageMaxTokens))")
        }
        if ($null -ne $LlamaCppMtmdBatchMaxTokens) {
            $serverArgs += @("--mtmd-batch-max-tokens", "$([Math]::Max(1, [int]$LlamaCppMtmdBatchMaxTokens))")
        }
        if ($reasoningBudget -ge 0 -and -not [string]::IsNullOrWhiteSpace($LlamaCppReasoningBudgetMessage)) {
            $serverArgs += @("--reasoning-budget-message", $LlamaCppReasoningBudgetMessage)
        }
        if ($null -ne $LlamaCppCacheReuse) {
            $serverArgs += @("--cache-reuse", "$([Math]::Max(0, [int]$LlamaCppCacheReuse))")
        }
        if (-not [string]::IsNullOrWhiteSpace($LlamaCppMtpModel)) {
            $draftGpuLayers = if ($LlamaCppBackend -eq "gpu") { "all" } else { "0" }
            $serverArgs += @("--model-draft", $LlamaCppMtpModel, "--spec-type", "draft-mtp",
                "--spec-draft-n-max", "$([Math]::Max(1, $LlamaCppSpecDraftNMax))", "--gpu-layers-draft", $draftGpuLayers)
        }
        if (-not $LlamaCppMmap) {
            $serverArgs += @("--load-mode", $(if ($LlamaCppMlock) { "mlock" } else { "none" }))
        } elseif ($LlamaCppMlock) {
            $serverArgs += @("--load-mode", "mmap+mlock")
        }
    }
    $launchId = "$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')-$([guid]::NewGuid().ToString('N'))"
    $logPath = Join-Path $SessionDir "server-$launchId.log"
    $errorLogPath = Join-Path $SessionDir "server-$launchId.err.log"
    $baseUrl = "http://${host_}:${port}"
    $serverEnvironment = @{}
    $exclusiveGpuDevice = "$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE".Trim()
    if (-not $useBasalt -and $exclusiveGpuDevice -match '^[1-9]\d*$') {
        $gpuRows = @(& nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>$null)
        $gpuUuids = @{}
        foreach ($gpuRow in $gpuRows) {
            $parts = $gpuRow.Split(',', 2)
            if ($parts.Count -eq 2) { $gpuUuids[$parts[0].Trim()] = $parts[1].Trim() }
        }
        if ($LASTEXITCODE -ne 0 -or -not $gpuUuids.ContainsKey('0') -or -not $gpuUuids.ContainsKey($exclusiveGpuDevice)) {
            throw "Cannot pin the shared llama.cpp server away from exclusive GPU ${exclusiveGpuDevice}: nvidia-smi did not confirm both physical GPU UUIDs."
        }
        $serverEnvironment['CUDA_VISIBLE_DEVICES'] = $gpuUuids['0']
    }
    if ($LlamaCppBackend -ne 'cpu') { Assert-MotionPrimaryGpuAvailable }
    # Persist an unknown process owner before spawn. If the wrapper is
    # interrupted between process creation and PID recording, a later run must
    # retain this session instead of assuming it is safe to start another one.
    $runtimeOwner = [ordered]@{
        kind = "process"
        service = "llama-server"
        pid = 0
        processIdentity = $null
        baseUrl = $baseUrl
    }
    Set-MotionServiceSessionRuntimeOwner `
        -SessionDirectory $sessionLeaseKey `
        -RuntimeOwner $runtimeOwner `
        -ServiceState "starting"
    Write-Host "Starting shared $LlamaCppServerCommand ($($serverArgs -join ' '))..."
    $launchAttemptStartedAt = [DateTime]::UtcNow
    try {
        $startParameters = @{
            FilePath = $LlamaCppServerCommand
            ArgumentList = @($serverArgs | ForEach-Object { if ($_ -match '\s') { '"{0}"' -f $_ } else { $_ } })
            RedirectStandardOutput = $logPath
            RedirectStandardError = $errorLogPath
            Environment = $serverEnvironment
            PassThru = $true
        }
        if (-not $IsLinux) { $startParameters.WindowStyle = 'Hidden' }
        $process = Start-Process @startParameters
    } catch {
        $launchError = $_
        $possibleServerProcess = $false
        $serverProcessName = [System.IO.Path]::GetFileNameWithoutExtension($LlamaCppServerCommand)
        for ($probeAttempt = 0; $probeAttempt -lt 4 -and -not $possibleServerProcess; $probeAttempt++) {
            try {
                $possibleServerProcess = @(
                    Get-Process -Name $serverProcessName -ErrorAction SilentlyContinue |
                        Where-Object { $_.StartTime.ToUniversalTime() -ge $launchAttemptStartedAt.AddSeconds(-1) }
                ).Count -gt 0
            } catch {
                # Inability to inspect a possible child is not proof that it
                # failed to start; keep the durable unknown owner in that case.
                $possibleServerProcess = $true
            }
            if (-not $possibleServerProcess -and $probeAttempt -lt 3) {
                Start-Sleep -Milliseconds 250
            }
        }
        $endpointResponding = $false
        try {
            $null = Invoke-RestMethod -Uri "$baseUrl/v1/models" -TimeoutSec 2
            $endpointResponding = $true
        } catch {
        }
        if (-not $possibleServerProcess -and -not $endpointResponding) {
            # Start-Process threw, no matching child appeared during the
            # observation window, and the configured endpoint is not serving.
            # This is the one case where the PID-zero owner is known to be a
            # failed launch rather than an interrupted post-spawn handoff.
            Set-MotionServiceSessionRuntimeOwner `
                -SessionDirectory $sessionLeaseKey `
                -RuntimeOwner $null `
                -ServiceState "stopped"
            $null = Release-MotionServiceSessionLease -SessionDirectory $sessionLeaseKey
            throw "Shared llama.cpp process launch failed before a child was created: $($launchError.Exception.Message)"
        }
        Write-Warning "Shared llama.cpp launch failed but a child process or responding endpoint may exist; retaining the unknown runtime owner."
        throw $launchError
    }
    $runtimeOwner.pid = $process.Id
    $runtimeOwner.processIdentity = (Get-MotionProcessIdentity -Process $process)
    Set-MotionServiceSessionRuntimeOwner `
        -SessionDirectory $sessionLeaseKey `
        -RuntimeOwner $runtimeOwner `
        -ServiceState "running"
    $deadline = (Get-Date).AddSeconds($LlamaCppServerStartupTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-MotionRunCancelRequested) {
            Stop-SharedLlamaServer -Server ([pscustomobject]@{
                processId = $process.Id
                sessionDir = $SessionDir
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            })
            Exit-IfMotionRunInterrupted
        }
        if ($process.HasExited) {
            if (Test-SharedLlamaServerStoppedByLiveExclusiveHandoff -SessionDir $SessionDir) {
                Write-Host "Shared llama.cpp startup was quiesced by a live exclusive GPU handoff; restart remains pending."
                $null = Release-MotionServiceSessionLease -SessionDirectory $sessionLeaseKey
                return $null
            }
            $stdoutTail = (Get-Content -LiteralPath $logPath -Tail 12 -ErrorAction SilentlyContinue) -join " | "
            $stderrTail = (Get-Content -LiteralPath $errorLogPath -Tail 12 -ErrorAction SilentlyContinue) -join " | "
            $serverName = if ($useBasalt) { "Basalt" } else { "llama.cpp" }
            $startupFailure = "Shared $serverName server exited during startup (code $($process.ExitCode)). Logs: $logPath, $errorLogPath. stdout: $stdoutTail stderr: $stderrTail"
            $null = Release-MotionServiceSessionLease -SessionDirectory $sessionLeaseKey
            if ($StartupAttempt -lt 3 -and -not ($useBasalt -and $process.ExitCode -eq 2)) {
                Write-Warning "$startupFailure Retrying server startup ($($StartupAttempt + 1)/3) without restarting the movement pass."
                $transitionLock.Dispose()
                $transitionLock = $null
                Start-Sleep -Seconds 2
                Exit-IfMotionRunInterrupted
                return Start-SharedLlamaServer -SessionDir $SessionDir -StartupAttempt ($StartupAttempt + 1)
            }
            throw $startupFailure
        }
        # Queued holders need our transition lock to quiesce this server; finish startup before releasing it.
        try {
            $health = Invoke-RestMethod -Uri "$baseUrl/health" -TimeoutSec 5
            if ($useBasalt -and ($health.service -ne "basalt" -or $health.model -ne $LlamaCppModel -or
                -not $health.loaded -or $health.loading -or -not $health.images)) {
                Start-Sleep -Seconds 2
                continue
            }
            $ready = [ordered]@{
                pid = $process.Id
                baseUrl = $baseUrl
                model = $LlamaCppModel
                parallel = $parallel
                startedAtUnixSeconds = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
            }
            $ready | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $SessionDir "ready.json") -Encoding UTF8
            Update-SharedLlamaServerHeartbeat -SessionDir $SessionDir
            Write-Host ("Shared inference server ready (pid {0}) at {1}." -f $process.Id, $baseUrl)
            return [pscustomobject]@{
                processId = $process.Id
                sessionDir = $SessionDir
                baseUrl = $baseUrl
                logPath = $logPath
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    $startupCleanupState = Stop-MotionProcessWithIdentity `
        -ProcessId $process.Id `
        -ExpectedProcessIdentity $runtimeOwner.processIdentity `
        -WaitTimeoutSeconds 10
    if ($startupCleanupState -ne "stopped") {
        Write-Warning "Shared llama.cpp startup timed out and process cleanup could not be confirmed (pid $($process.Id), state $startupCleanupState)."
    }
    @{ error = "Timed out waiting for shared llama.cpp server startup after $LlamaCppServerStartupTimeoutSeconds seconds." } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $SessionDir "startup_error.json") -Encoding UTF8
    throw "Timed out waiting for shared llama.cpp server startup after $LlamaCppServerStartupTimeoutSeconds seconds. Logs: $logPath"
    } finally {
        if ($null -ne $transitionLock) {
            $transitionLock.Dispose()
        }
    }
}

function Assert-ExistingSharedLlamaServer {
    param(
        [string]$SessionDir,
        [string]$BaseUrl,
        [string]$Model,
        [int]$Parallel,
        [Nullable[int]]$ContextSize,
        [Nullable[int]]$BatchSize,
        [Nullable[int]]$UBatchSize
    )

    $ownerPath = Join-Path $SessionDir ".motion_workspace.owner.json"
    $readyPath = Join-Path $SessionDir "ready.json"
    $heartbeatPath = Join-Path $SessionDir "heartbeat.json"
    foreach ($requiredPath in @($ownerPath, $readyPath, $heartbeatPath)) {
        if (-not (Test-Path -LiteralPath $requiredPath -PathType Leaf)) {
            throw "Cannot attach to shared llama.cpp session; required owner evidence is missing: $requiredPath"
        }
    }

    try {
        $owner = Get-Content -LiteralPath $ownerPath -Raw | ConvertFrom-ReconstructionJson
        $ready = Get-Content -LiteralPath $readyPath -Raw | ConvertFrom-ReconstructionJson
        $heartbeat = Get-Content -LiteralPath $heartbeatPath -Raw | ConvertFrom-ReconstructionJson
    } catch {
        throw "Cannot attach to shared llama.cpp session; owner evidence is unreadable: $SessionDir ($($_.Exception.Message))"
    }

    $runtimeOwner = Get-ObjectProperty -Object $owner -Name "runtimeOwner"
    $ownerPid = 0
    $serverPid = 0
    try { $ownerPid = [int]$owner.pid } catch {}
    try { $serverPid = [int]$runtimeOwner.pid } catch {}
    $normalizedSession = [System.IO.Path]::GetFullPath($SessionDir).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
    )
    $normalizedOwnerWorkspace = [System.IO.Path]::GetFullPath([string]$owner.workspaceRoot).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
    )
    $supervisorCommandLine = ""
    if ($IsLinux) {
        $cmdlinePath = "/proc/$ownerPid/cmdline"
        if (Test-Path -LiteralPath $cmdlinePath) {
            try {
                $supervisorCommandLine = (([System.IO.File]::ReadAllText($cmdlinePath) -replace "`0", " ").Trim())
            } catch {}
        }
    } else {
        $supervisorProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerPid" -ErrorAction SilentlyContinue
        $supervisorCommandLine = [string]$supervisorProcess.CommandLine
    }
    if ($ownerPid -le 0 -or $null -eq (Get-Process -Id $ownerPid -ErrorAction SilentlyContinue) -or
        [string]::IsNullOrWhiteSpace([string]$owner.ownerToken) -or
        [string]$owner.serviceState -ne "running" -or
        -not [string]::Equals($normalizedSession, $normalizedOwnerWorkspace, [StringComparison]::OrdinalIgnoreCase) -or
        $supervisorCommandLine -notmatch '(?i)run_exercise_motion_workout_plan\.ps1' -or
        $supervisorCommandLine -notmatch '(?i)-SharedLlamaServerOnly' -or
        [string]$runtimeOwner.kind -ne "process" -or
        [string]$runtimeOwner.service -ne "llama-server" -or
        $serverPid -le 0 -or
        (Get-MotionServiceRuntimeState -RuntimeOwner $runtimeOwner) -ne "running") {
        throw "Cannot attach to shared llama.cpp session; the supervisor or server owner identity is not verified: $SessionDir"
    }

    if ([int]$ready.pid -ne $serverPid -or
        [int]$ready.parallel -ne $Parallel -or
        -not [string]::Equals([string]$ready.baseUrl, $BaseUrl, [StringComparison]::OrdinalIgnoreCase) -or
        -not [string]::Equals([string]$runtimeOwner.baseUrl, $BaseUrl, [StringComparison]::OrdinalIgnoreCase) -or
        -not [string]::Equals([string]$ready.model, $Model, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Cannot attach to shared llama.cpp session; ready owner profile differs from this run: $SessionDir"
    }

    $commandLine = ""
    if ($IsLinux) {
        $cmdlinePath = "/proc/$serverPid/cmdline"
        if (Test-Path -LiteralPath $cmdlinePath) {
            try {
                $commandLine = (([System.IO.File]::ReadAllText($cmdlinePath) -replace "`0", " ").Trim())
            } catch {}
        }
    } else {
        $serverProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
        $commandLine = [string]$serverProcess.CommandLine
    }
    if ([string]::IsNullOrWhiteSpace($commandLine)) {
        throw "Cannot attach to shared llama.cpp session; server command line is unavailable for profile validation: $SessionDir"
    }
    foreach ($profileArgument in @(
        @("--parallel", $Parallel),
        @("--ctx-size", $ContextSize),
        @("--batch-size", $BatchSize),
        @("--ubatch-size", $UBatchSize)
    )) {
        if ($null -eq $profileArgument[1]) { continue }
        $expectedArgument = [regex]::Escape("$($profileArgument[0])") + "\s+" + [regex]::Escape("$($profileArgument[1])")
        if ($commandLine -notmatch "(?i)(?<!\S)$expectedArgument(?!\S)") {
            throw "Cannot attach to shared llama.cpp session; server command line does not match '$expectedArgument': $SessionDir"
        }
    }

    $heartbeatUnixSeconds = 0L
    try { $heartbeatUnixSeconds = [long]$heartbeat.updatedAtUnixSeconds } catch {}
    $heartbeatAgeSeconds = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - $heartbeatUnixSeconds
    if ($heartbeatUnixSeconds -le 0 -or $heartbeatAgeSeconds -lt 0 -or $heartbeatAgeSeconds -gt 30) {
        throw "Cannot attach to shared llama.cpp session; supervisor heartbeat is stale or invalid: $SessionDir"
    }

    try {
        $null = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 5
        $models = Invoke-RestMethod -Uri "$BaseUrl/v1/models" -TimeoutSec 5
    } catch {
        throw "Cannot attach to shared llama.cpp session; endpoint health check failed: $BaseUrl ($($_.Exception.Message))"
    }
    $modelRows = @()
    if ($null -ne $models.models) { $modelRows += @($models.models) }
    if ($null -ne $models.data) { $modelRows += @($models.data) }
    $matchingModel = @($modelRows | Where-Object {
        [string]::Equals([string]$_.id, $Model, [StringComparison]::OrdinalIgnoreCase) -or
        [string]::Equals([string]$_.model, $Model, [StringComparison]::OrdinalIgnoreCase) -or
        [string]::Equals([string]$_.name, $Model, [StringComparison]::OrdinalIgnoreCase)
    })
    if ($matchingModel.Count -eq 0) {
        throw "Cannot attach to shared llama.cpp session; endpoint does not report the expected model: $Model"
    }

    return [pscustomobject]@{
        supervisorPid = $ownerPid
        serverPid = $serverPid
        baseUrl = $BaseUrl
        model = $Model
        parallel = $Parallel
        heartbeatAgeSeconds = $heartbeatAgeSeconds
    }
}

function Resolve-SharedLlamaSessionDirectory {
    param([string]$Path, [switch]$AttachExisting)

    if ($AttachExisting) {
        if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
            throw "Cannot attach to shared llama.cpp session; session directory does not exist: $Path"
        }
    } else {
        New-Item -ItemType Directory -Force -Path $Path | Out-Null
    }
    return (Resolve-Path -LiteralPath $Path).Path
}

function Update-SharedLlamaServerHeartbeat {
    param([string]$SessionDir)

    @{ updatedAtUnixSeconds = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $SessionDir "heartbeat.json") -Encoding UTF8
}

function Test-SharedLlamaServerRestartAdmission {
    param(
        [bool]$RestartRequired,
        [bool]$StartRequested,
        [bool]$ReadyMarkerExists,
        [bool]$LiveExclusiveHandoffActive = $false,
        [int]$SafeBakeRunningJobCount,
        [int]$UnsafeBakeRunningJobCount,
        [int]$PrefetchRunningJobCount,
        [int]$PendingPrefetchCount,
        [int]$DiscoveryRunningJobCount,
        [int]$PendingDiscoveryCount,
        [int]$PendingLegacyBakeCount
    )

    if ($LiveExclusiveHandoffActive) {
        return $false
    }

    $hasWork = (
        $SafeBakeRunningJobCount -gt 0 -or
        $PrefetchRunningJobCount -gt 0 -or
        $PendingPrefetchCount -gt 0 -or
        $DiscoveryRunningJobCount -gt 0 -or
        $PendingDiscoveryCount -gt 0 -or
        $PendingLegacyBakeCount -gt 0
    )
    $hasRestartSignal = $RestartRequired -or $StartRequested -or -not $ReadyMarkerExists
    return [bool]($UnsafeBakeRunningJobCount -eq 0 -and $hasWork -and $hasRestartSignal)
}

function Test-SharedLlamaExclusiveHandoffActive {
    param([string]$SessionDir)

    # An idle extractor still occupies VRAM between GPU operations. Its owner
    # clears this marker after releasing the worker for the next VLM request.
    $holdersPath = Join-Path $SessionDir "generation-holders"
    if (Test-Path -LiteralPath $holdersPath -PathType Container) {
        foreach ($holderPath in @(Get-ChildItem -LiteralPath $holdersPath -Filter '*.json' -File)) {
            try {
                $holder = Get-Content -LiteralPath $holderPath.FullName -Raw | ConvertFrom-Json
                $holderState = Get-MotionProcessIdentityState -ProcessId ([int]$holder.pid) -ExpectedProcessIdentity ([long]$holder.processIdentity)
                if ($holderState -ne "stopped") { return $true }
            } catch { return $true }
        }
    }
    $stopIntentPath = Join-Path $SessionDir "stop_intent.json"
    if (-not (Test-Path -LiteralPath $stopIntentPath -PathType Leaf)) {
        return $false
    }
    try {
        $intent = Get-Content -LiteralPath $stopIntentPath -Raw | ConvertFrom-Json
        $ownerPid = [int]$intent.pid
        $ownerIdentity = [long]$intent.processIdentity
        if ($ownerPid -le 0 -or
            (Get-MotionProcessIdentityState -ProcessId $ownerPid -ExpectedProcessIdentity $ownerIdentity) -ne "running") {
            return $false
        }
        $counterPath = Join-Path (Join-Path $SessionDir "in-flight") ("{0}.json" -f $ownerPid)
        if (-not (Test-Path -LiteralPath $counterPath -PathType Leaf)) {
            return $false
        }
        $counter = Get-Content -LiteralPath $counterPath -Raw | ConvertFrom-Json
        return [bool]([int]$counter.pid -eq $ownerPid -and
            [long]$counter.processIdentity -eq $ownerIdentity)
    } catch {
        return $false
    }
}

function Test-SharedLlamaServerStoppedByLiveExclusiveHandoff {
    param([string]$SessionDir)

    if (-not (Test-SharedLlamaExclusiveHandoffActive -SessionDir $SessionDir)) {
        return $false
    }
    try {
        $intent = Get-Content -LiteralPath (Join-Path $SessionDir "stop_intent.json") -Raw | ConvertFrom-Json
        $stopped = Get-Content -LiteralPath (Join-Path $SessionDir "stopped.json") -Raw | ConvertFrom-Json
        return [bool]([int]$stopped.stoppedByPid -eq [int]$intent.pid)
    } catch {
        return $false
    }
}

function Get-SharedLlamaBakeRestartCounts {
    param([object[]]$RunningJobs)

    # A staged wave owns the exclusive GPU only during RECONSTRUCTION generation. Its
    # source and final validation phases need the shared vision server, so a
    # blanket "any bake job" gate can strand those phases after a model
    # handoff. Treat unknown/missing checkpoints conservatively.
    $safeStages = @("source_validation", "reconstruction_released", "cpu_preparation", "final_validation", "generation_and_validation")
    $safeCount = 0
    $unsafeCount = 0
    foreach ($job in @($RunningJobs)) {
        if ($job.IsStagedCompletion) { continue }
        if (-not ($job.PSObject.Properties.Name -contains "IsStagedWave") -or
            -not $job.IsStagedWave -or
            -not ($job.PSObject.Properties.Name -contains "WaveWorkspace") -or
            [string]::IsNullOrWhiteSpace([string]$job.WaveWorkspace)) {
            # Shared clients publish exclusive GPU ownership through the handoff protocol.
            if ($job.PSObject.Properties.Name -contains "WorkItem" -and
                $null -ne $job.WorkItem -and
                $job.WorkItem.PSObject.Properties.Name -contains "bakeArgs" -and
                '--shared-llama-server' -in @($job.WorkItem.bakeArgs)) {
                $safeCount++
            } else {
                $unsafeCount++
            }
            continue
        }
        $checkpointPath = Join-Path $job.WaveWorkspace "staged_wave_checkpoint.json"
        if (-not (Test-Path -LiteralPath $checkpointPath)) {
            # A request still in the service queue has not acquired the GPU.
            if ($job.PSObject.Properties.Name -contains "RequestId" -and
                -not [string]::IsNullOrWhiteSpace([string]$script:StagedWaveServiceQueueRoot) -and
                (Test-Path -LiteralPath (Join-Path (Join-Path $script:StagedWaveServiceQueueRoot "requests") "$($job.RequestId).json"))) {
                $safeCount++
                continue
            }
            $unsafeCount++
            continue
        }
        try {
            $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw | ConvertFrom-ReconstructionJson
            if ([string]$checkpoint.stage -in $safeStages) {
                $safeCount++
            } else {
                $unsafeCount++
            }
        } catch {
            $unsafeCount++
        }
    }
    return [pscustomobject]@{
        safeBakeRunningJobCount = $safeCount
        unsafeBakeRunningJobCount = $unsafeCount
    }
}

function Stop-SharedLlamaServer {
    param([object]$Server)

    if ($null -eq $Server) {
        return $true
    }
    $sessionDir = $Server.sessionDir
    Set-MotionServiceSessionState `
        -SessionDirectory $Server.sessionLeaseKey `
        -RuntimeOwner $Server.runtimeOwner `
        -ServiceState "stopping"
    try {
        # Close attached clients' admission gates before draining, mirroring the
        # Python quiesce protocol's stop-intent ordering.
        $supervisorProcess = Get-Process -Id $PID -ErrorAction SilentlyContinue
        $supervisorIdentity = $null
        if ($null -ne $supervisorProcess) {
            try { $supervisorIdentity = (Get-MotionProcessIdentity -Process $supervisorProcess) } catch {}
        }
        @{ pid = $PID; processIdentity = $supervisorIdentity; requestedAtUnixSeconds = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $sessionDir "stop_intent.json") -Encoding UTF8
    } catch {
    }
    $deadline = (Get-Date).AddSeconds($SharedLlamaServerStopDrainTimeoutSeconds)
    $drainCompleted = $false
    while ((Get-Date) -lt $deadline) {
        $live = @(Get-SharedLlamaLiveInflightCounters -SessionDir $sessionDir)
        if ($live.Count -eq 0) {
            $drainCompleted = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    $remainingRequests = @(Get-SharedLlamaLiveInflightCounters -SessionDir $sessionDir)
    if (-not $drainCompleted -and $remainingRequests.Count -gt 0) {
        Remove-Item -LiteralPath (Join-Path $sessionDir "stop_intent.json") -Force -ErrorAction SilentlyContinue
        Write-Warning "Shared llama.cpp server drain timed out with $($remainingRequests.Count) live client counter(s); leaving the server running."
        $null = Release-MotionServiceSessionLease -SessionDirectory $Server.sessionLeaseKey
        return $false
    }

    $stopState = Stop-MotionProcessWithIdentity `
        -ProcessId ([int]$Server.processId) `
        -ExpectedProcessIdentity $Server.runtimeOwner.processIdentity `
        -WaitTimeoutSeconds 10
    if ($stopState -ne "stopped") {
        Write-Warning "Shared llama.cpp server shutdown could not be confirmed (pid $($Server.processId), state $stopState)."
    }
    $runtimeState = Release-MotionServiceSessionLease -SessionDirectory $Server.sessionLeaseKey
    if ($runtimeState -eq "stopped") {
        foreach ($marker in @("stop_intent.json", "ready.json", "heartbeat.json")) {
            $path = Join-Path $sessionDir $marker
            if (Test-Path -LiteralPath $path) {
                Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
            }
        }
        @{ stoppedByPid = $PID; stoppedAtUnixSeconds = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() } |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $sessionDir "stopped.json") -Encoding UTF8
    } else {
        Write-Warning "Shared llama.cpp server shutdown could not be confirmed; preserving its session markers and owner evidence."
    }
    return $runtimeState -eq "stopped" -and $stopState -eq "stopped"
}

function Start-GvhmrWarmWorkerSingle {
    param(
        [string]$SessionDir,
        [string]$MountRoot,
        [string]$WorkerScriptPath,
        [ValidateSet("combined", "preprocess", "predict")]
        [string]$StageMode = "combined",
        [string]$PhysicalGpuDevice
    )

    # Resolve before acquiring a lease. Run the ID itself so a moved tag
    # cannot give the cache a different identity than the loaded model.
    $workerImageIdentity = (Invoke-BoundedMotionDocker -Arguments @("image", "inspect", "--format={{.Id}}", $ReconstructionDockerImage) 2>$null)
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace([string]$workerImageIdentity)) {
        throw "Cannot resolve immutable Docker image identity for the GVHMR $StageMode worker."
    }
    $workerImageIdentity = ([string]$workerImageIdentity).Trim()

    $containerName = "mwa-gvhmr-worker-$([guid]::NewGuid().ToString('N'))"
    $dockerArgs = @("run", "-d", "--rm", "--name", $containerName)
    if ($IsLinux) {
        if ($env:EXERCISE_MOTION_WORKER_MEMORY) {
            $dockerArgs += @("--label", $env:EXERCISE_MOTION_WORKER_LABEL,
                "--memory", $env:EXERCISE_MOTION_WORKER_MEMORY,
                "--memory-swap", $env:EXERCISE_MOTION_WORKER_MEMORY)
        }
        $hostUid = (& id -u).Trim()
        $hostGid = (& id -g).Trim()
        if ($hostUid -notmatch '^\d+$' -or $hostGid -notmatch '^\d+$') {
            throw "Cannot determine host UID/GID for the GVHMR worker."
        }
        $dockerArgs += @("--user", "${hostUid}:${hostGid}",
            "--tmpfs", "/tmp:rw,nosuid,nodev,size=2g", "--env", "HOME=/tmp",
            "--env", "XDG_CACHE_HOME=/tmp/.cache", "--env", "MPLCONFIGDIR=/tmp/matplotlib")
    }
    $dockerArgs += @("--env", "GVHMR_IMAGE_IDENTITY=$workerImageIdentity")
    $workerGpuSelection = $ReconstructionDockerGpus
    if ($parallelFeatures -and $StageMode -eq "combined") {
        # The direct mount helper orders CUDA UUIDs so HMR2 is cuda:0 and ViTPose is cuda:1.
        $PhysicalGpuDevice = $env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE
        $workerGpuSelection = "device=$PhysicalGpuDevice,0"
        $dockerArgs += @("--env", "GVHMR_VITPOSE_HOST_GPU=0")
    } elseif (-not [string]::IsNullOrWhiteSpace($PhysicalGpuDevice)) {
        $gpuRows = @(& nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>$null)
        $gpuUuids = @{}
        foreach ($gpuRow in $gpuRows) {
            $parts = ([string]$gpuRow).Split(',', 2)
            if ($parts.Count -eq 2) { $gpuUuids[$parts[0].Trim()] = $parts[1].Trim() }
        }
        if ($LASTEXITCODE -ne 0 -or -not $gpuUuids.ContainsKey($PhysicalGpuDevice)) {
            throw "Cannot pin the GVHMR $StageMode worker to physical GPU ${PhysicalGpuDevice}: nvidia-smi did not confirm that device."
        }
        $physicalGpuUuid = $gpuUuids[$PhysicalGpuDevice]
        $dockerArgs += @("--env", "CUDA_VISIBLE_DEVICES=$physicalGpuUuid")
        $workerGpuSelection = "device=$physicalGpuUuid"
    } else {
        $exclusiveDevice = "$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE".Trim()
        if (-not [string]::IsNullOrWhiteSpace($exclusiveDevice) -and $exclusiveDevice -ne '0') {
        if ($exclusiveDevice -notmatch '^[1-9]\d*$') {
            throw "EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE must be a CUDA device index, got '$exclusiveDevice'."
        }
        $gpuRows = @(& nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>$null)
        $gpuUuids = @{}
        foreach ($gpuRow in $gpuRows) {
            $parts = ([string]$gpuRow).Split(',', 2)
            if ($parts.Count -eq 2) { $gpuUuids[$parts[0].Trim()] = $parts[1].Trim() }
        }
        if (
            $LASTEXITCODE -ne 0 -or
            -not $gpuUuids.ContainsKey('0') -or
            -not $gpuUuids.ContainsKey($exclusiveDevice) -or
            $gpuUuids['0'] -eq $gpuUuids[$exclusiveDevice]
        ) {
            throw "Cannot pin the warm GVHMR worker to exclusive GPU ${exclusiveDevice}: nvidia-smi did not confirm distinct GPU UUIDs."
        }
        $reconstructionUuid = $gpuUuids[$exclusiveDevice]
        $dockerArgs += @("--env", "CUDA_VISIBLE_DEVICES=$reconstructionUuid")
        $configuredSelection = "$workerGpuSelection".Trim()
        if ([string]::IsNullOrWhiteSpace($configuredSelection) -or $configuredSelection -ieq 'all') {
            $workerGpuSelection = "device=$reconstructionUuid"
        } else {
            $separatorIndex = $configuredSelection.IndexOf('=')
            $selectorName = if ($separatorIndex -ge 0) { $configuredSelection.Substring(0, $separatorIndex).Trim() } else { '' }
            $selectorValue = if ($separatorIndex -ge 0) { $configuredSelection.Substring($separatorIndex + 1).Trim() } else { '' }
            if (
                $separatorIndex -lt 0 -or
                $selectorName.Trim() -ine 'device' -or
                $selectorValue -match ',' -or
                $selectorValue.Trim() -notin @($exclusiveDevice, $reconstructionUuid)
            ) {
                throw "Warm GVHMR GPU selection '$configuredSelection' conflicts with exclusive GPU ${exclusiveDevice}."
            }
            $workerGpuSelection = "device=$reconstructionUuid"
        }
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($workerGpuSelection)) {
        $nvidiaMode = "$env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE".Trim().ToLowerInvariant()
        if ($null -eq $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE -or $nvidiaMode -eq "toolkit") {
            $dockerArgs += @("--gpus", $workerGpuSelection)
        } elseif ($nvidiaMode -eq "devices") {
            # Reuse the same opt-in, validated device and driver mounts as
            # cold GVHMR runs; this does not change the Docker daemon.
            $gpuArgJson = & $PythonCommand -c 'import json,sys; from exercise_motion_pkg.docker_nvidia_passthrough import docker_gpu_args; print(json.dumps(docker_gpu_args(sys.argv[1])))' $workerGpuSelection 2>&1
            if ($LASTEXITCODE -ne 0) {
                throw "Cannot prepare direct NVIDIA device mounts for GVHMR: $gpuArgJson"
            }
            $dockerArgs += @($gpuArgJson | ConvertFrom-Json)
        } else {
            throw "Unsupported EXERCISE_MOTION_DOCKER_NVIDIA_MODE: $nvidiaMode"
        }
    }
    $warmWorkerRetentionPath = Join-Path (Split-Path -Parent $WorkerScriptPath) "warm_worker_retention.py"
        $dockerArgs += @("--shm-size", "8g")
        $dockerArgs += @(
            "-v", "$((Join-Path (Split-Path -Parent $WorkerScriptPath) 'gvhmr_inference.py')):/worker/gvhmr_inference.py:ro",
            "-v", "$((Join-Path (Split-Path -Parent $WorkerScriptPath) 'gvhmr_pkl_export.py')):/worker/gvhmr_pkl_export.py:ro",
            "-v", "$($MountRoot):/workspace",
            "-v", "$($SessionDir):/worker_state",
            "-v", "$($WorkerScriptPath):/worker/gvhmr_warm_worker.py:ro",
            "-v", "$($warmWorkerRetentionPath):/worker/warm_worker_retention.py:ro",
            "-w", "/opt/gvhmr",
            $workerImageIdentity,
            "python", "-u", "/worker/gvhmr_warm_worker.py",
            "--state-dir", "/worker_state",
            "--stage-mode", $StageMode,
            "--gpu-device", $(if ([string]::IsNullOrWhiteSpace($PhysicalGpuDevice)) { "0" } else { $PhysicalGpuDevice })
        )

    $sessionLeaseKey = Acquire-MotionServiceSessionLease `
        -SessionDirectory $SessionDir `
        -Stage "GVHMR warm-worker service"
    New-Item -ItemType Directory -Force -Path $SessionDir | Out-Null
    $workerQueueDirectories = @("jobs", "running", "results", "job_logs", "ambiguous")
    foreach ($child in $workerQueueDirectories) {
        New-Item -ItemType Directory -Force -Path (Join-Path $SessionDir $child) | Out-Null
    }
    # Preserve unclaimed jobs; the worker classifies claimed jobs before model loading.
    foreach ($staleFile in @("ready.json", "heartbeat.json", "startup_error.json", "stop", "stopped.json")) {
        $path = Join-Path $SessionDir $staleFile
        if (Test-Path -LiteralPath $path) {
            Remove-Item -LiteralPath $path -Force
        }
    }

    $runtimeOwner = [ordered]@{
        kind = "docker"
        service = "gvhmr-warm-worker"
        containerName = $containerName
        containerId = $null
    }
    Set-MotionServiceSessionRuntimeOwner `
        -SessionDirectory $sessionLeaseKey `
        -RuntimeOwner $runtimeOwner `
        -ServiceState "starting"

    if ($script:GvhmrWorkerStartedOnce) {
        Write-Host "Restarting motion extractor..."
    } else {
        Write-Host "Starting motion extractor..."
        $script:GvhmrWorkerStartedOnce = $true
    }
    $launchRequestedAt = [DateTimeOffset]::UtcNow
    $containerId = (Invoke-BoundedMotionDocker -Arguments $dockerArgs -TimeoutSeconds 45 2>&1)
    $dockerReturnedAt = [DateTimeOffset]::UtcNow
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start warm GVHMR worker container: $containerId"
    }
    $containerId = ([string]$containerId).Trim()
    $runtimeOwner.containerId = $containerId
    Set-MotionServiceSessionRuntimeOwner `
        -SessionDirectory $sessionLeaseKey `
        -RuntimeOwner $runtimeOwner `
        -ServiceState "running"
    $readyPath = Join-Path $SessionDir "ready.json"
    $startupErrorPath = Join-Path $SessionDir "startup_error.json"
    $deadline = (Get-Date).AddSeconds($GvhmrWorkerStartupTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-MotionRunCancelRequested) {
            # The caller has no worker handle until startup returns.
            Stop-GvhmrWarmWorker -Worker ([pscustomobject]@{
                containerName = $containerName
                containerId = $containerId
                sessionDir = $SessionDir
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            })
            Exit-IfMotionRunInterrupted
        }
        if (Test-Path -LiteralPath $readyPath) {
            $ready = Get-Content -LiteralPath $readyPath -Raw | ConvertFrom-Json
            $readyObservedAt = [DateTimeOffset]::UtcNow
            Write-Host ("Motion extractor ready in {0}s ({1})." -f $ready.loadSeconds, $ready.gpuName)
            # Launch-side phases, kept apart from the worker's own load phases in ready.json:
            # docker create+start (to docker returning), then entrypoint-to-ready as seen here.
            $launchTimings = [ordered]@{
                stageMode = $StageMode
                gpuSelection = $workerGpuSelection
                launchRequestedAt = $launchRequestedAt.ToString("o")
                dockerReturnedAt = $dockerReturnedAt.ToString("o")
                readyObservedAt = $readyObservedAt.ToString("o")
                dockerRunSeconds = [math]::Round(($dockerReturnedAt - $launchRequestedAt).TotalSeconds, 3)
                dockerReturnToReadySeconds = [math]::Round(($readyObservedAt - $dockerReturnedAt).TotalSeconds, 3)
                workerLoadSeconds = $ready.loadSeconds
            }
            try {
                $launchTimings | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $SessionDir "worker_launch.json") -Encoding UTF8
            } catch {
            }
            Write-Host ("Motion extractor launch: docker run {0}s, ready {1}s after docker returned." -f $launchTimings.dockerRunSeconds, $launchTimings.dockerReturnToReadySeconds)
            return [pscustomobject]@{
                containerName = $containerName
                containerId = $containerId
                sessionDir = $SessionDir
                mountRoot = $MountRoot
                readyPath = $readyPath
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            }
        }
        if (Test-Path -LiteralPath $startupErrorPath) {
            $errorPayload = Get-Content -LiteralPath $startupErrorPath -Raw
            try {
                Invoke-BoundedMotionDocker -Arguments @("logs", $containerName) 2>&1 | Add-Content -LiteralPath (Join-Path $SessionDir "container.log") -Encoding UTF8
            } catch {
            }
            Stop-GvhmrWarmWorker -Worker ([pscustomobject]@{
                containerName = $containerName
                containerId = $containerId
                sessionDir = $SessionDir
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            })
            throw "Warm GVHMR worker failed during startup: $errorPayload"
        }
        $running = (Invoke-BoundedMotionDocker -Arguments @("inspect", "-f", "{{.State.Running}}", $containerName) 2>$null)
        if ($LASTEXITCODE -ne 0 -or "$running".Trim().ToLowerInvariant() -ne "true") {
            $logs = (Invoke-BoundedMotionDocker -Arguments @("logs", $containerName) 2>&1)
            Stop-GvhmrWarmWorker -Worker ([pscustomobject]@{
                containerName = $containerName
                containerId = $containerId
                sessionDir = $SessionDir
                sessionLeaseKey = $sessionLeaseKey
                runtimeOwner = $runtimeOwner
            })
            throw "Warm GVHMR worker container exited before ready. Logs: $logs"
        }
        Start-Sleep -Seconds 2
    }
    try {
        Invoke-BoundedMotionDocker -Arguments @("logs", $containerName) 2>&1 | Add-Content -LiteralPath (Join-Path $SessionDir "container.log") -Encoding UTF8
    } catch {
    }
    Stop-GvhmrWarmWorker -Worker ([pscustomobject]@{
        containerName = $containerName
        containerId = $containerId
        sessionDir = $SessionDir
        sessionLeaseKey = $sessionLeaseKey
        runtimeOwner = $runtimeOwner
    })
    throw "Timed out waiting for warm GVHMR worker startup after $GvhmrWorkerStartupTimeoutSeconds seconds."
}

function Start-GvhmrWarmWorker {
    param(
        [string]$SessionDir,
        [string]$MountRoot,
        [string]$WorkerScriptPath,
        [switch]$StageSplit
    )

    if (-not $StageSplit) {
        return Start-GvhmrWarmWorkerSingle -SessionDir $SessionDir -MountRoot $MountRoot -WorkerScriptPath $WorkerScriptPath
    }
    $preprocessGpu = "$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE".Trim()
    $preprocess = $null
    try {
        $preprocess = Start-GvhmrWarmWorkerSingle `
            -SessionDir (Join-Path $SessionDir "preprocess") `
            -MountRoot $MountRoot `
            -WorkerScriptPath $WorkerScriptPath `
            -StageMode preprocess `
            -PhysicalGpuDevice $preprocessGpu
        $prediction = Start-GvhmrWarmWorkerSingle `
            -SessionDir (Join-Path $SessionDir "predict") `
            -MountRoot $MountRoot `
            -WorkerScriptPath $WorkerScriptPath `
            -StageMode predict `
            -PhysicalGpuDevice "0"
        return [pscustomobject]@{
            workers = @($preprocess, $prediction)
            containerName = $prediction.containerName
            sessionDir = $SessionDir
            split = $true
        }
    } catch {
        if ($null -ne $preprocess) {
            Stop-GvhmrWarmWorker -Worker ([pscustomobject]@{
                workers = @($preprocess)
                sessionDir = $SessionDir
                split = $true
            })
        } else {
            $rootState = Release-MotionServiceSessionLease -SessionDirectory $SessionDir
            if ($rootState -eq "stopped") {
                @{ status = "stopped"; stoppedByPid = $PID } | ConvertTo-Json |
                    Set-Content -LiteralPath (Join-Path $SessionDir "stopped.json") -Encoding UTF8
            }
        }
        throw
    }
}

function Stop-GvhmrWarmWorker {
    param([object]$Worker)
    if ($null -eq $Worker) {
        return $true
    }
    if ($Worker.PSObject.Properties.Name -contains "workers") {
        $childrenStopped = $true
        foreach ($childWorker in @($Worker.workers)) {
            if (-not (Stop-GvhmrWarmWorker -Worker $childWorker)) {
                $childrenStopped = $false
            }
        }
        $rootState = Release-MotionServiceSessionLease -SessionDirectory $Worker.sessionDir
        if ($rootState -eq "stopped") {
            @{ status = "stopped"; stoppedByPid = $PID } | ConvertTo-Json |
                Set-Content -LiteralPath (Join-Path $Worker.sessionDir "stopped.json") -Encoding UTF8
        } else {
            Write-Warning "Split GVHMR root session shutdown could not be confirmed; preserving its owner evidence."
        }
        return $childrenStopped -and $rootState -eq "stopped"
    }
    Set-MotionServiceSessionState `
        -SessionDirectory $Worker.sessionLeaseKey `
        -RuntimeOwner $Worker.runtimeOwner `
        -ServiceState "stopping"
    try {
        "stop" | Set-Content -LiteralPath (Join-Path $Worker.sessionDir "stop") -Encoding UTF8
    } catch {
    }
    try {
        Invoke-BoundedMotionDocker -Arguments @("stop", "--time", "10", $Worker.containerName) -TimeoutSeconds 25 | Out-Null
    } catch {
        Write-Warning "Failed to stop warm RECONSTRUCTION worker container '$($Worker.containerName)': $($_.Exception.Message)"
    }
    $runtimeState = Release-MotionServiceSessionLease -SessionDirectory $Worker.sessionLeaseKey
    if ($runtimeState -eq "stopped") {
        # Docker termination may bypass the worker's Python finally block.
        foreach ($marker in @("ready.json", "heartbeat.json")) {
            Remove-Item -LiteralPath (Join-Path $Worker.sessionDir $marker) -Force -ErrorAction SilentlyContinue
        }
        @{ status = "stopped"; stoppedByPid = $PID } | ConvertTo-Json |
            Set-Content -LiteralPath (Join-Path $Worker.sessionDir "stopped.json") -Encoding UTF8
    } else {
        Write-Warning "Warm $($Worker.runtimeOwner.service) shutdown could not be confirmed; preserving its session owner evidence."
    }
    return $runtimeState -eq "stopped"
}

function Remove-IntermediateArtifactFile {
    param([string]$Path)

    $retryDelaysMilliseconds = @(100, 250, 500)
    for ($attempt = 0; $attempt -le $retryDelaysMilliseconds.Count; $attempt++) {
        try {
            Remove-Item -LiteralPath $Path -Force -ErrorAction Stop
            return
        } catch {
            $exception = $_.Exception
            $sharingViolation = $false
            while ($null -ne $exception) {
                if (($exception.HResult -band 0xFFFF) -in @(32, 33)) {
                    $sharingViolation = $true
                    break
                }
                $exception = $exception.InnerException
            }
            if (-not $sharingViolation) {
                throw
            }
            if ($attempt -lt $retryDelaysMilliseconds.Count) {
                Start-Sleep -Milliseconds $retryDelaysMilliseconds[$attempt]
                continue
            }
            Write-Warning "Retaining locked intermediate artifact after bounded cleanup retries: $Path"
            return
        }
    }
}

function Remove-ExerciseIntermediateArtifacts {
    param([object]$WorkItem)

    if ($ArtifactRetention -eq "full") {
        return
    }

    foreach ($path in @($WorkItem.bakeWorkspace)) {
        if (-not [string]::IsNullOrWhiteSpace($path) -and (Test-Path -LiteralPath $path)) {
            $bakeRoot = [IO.Path]::GetFullPath($path).TrimEnd([IO.Path]::DirectorySeparatorChar, [IO.Path]::AltDirectorySeparatorChar)
            $bakePrefix = $bakeRoot + [IO.Path]::DirectorySeparatorChar
            $preservedFiles = @{}
            $selectionPath = Join-Path $bakeRoot "selection_manifest.json"
            if (Test-Path -LiteralPath $selectionPath -PathType Leaf) {
                try {
                    $bakeSelection = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-ReconstructionJson
                    $selected = $bakeSelection.selected
                    $clearance = if ($selected) { $selected.sourceSelectionClearance } else { $null }
                    if ($clearance -and $clearance.status -in @("cleared", "not_required")) {
                        $proofPaths = @($clearance.sourceManifestPath, $clearance.selectedSegmentPath)
                        if ($clearance.status -eq "cleared") {
                            $proofPaths += @($clearance.sourceCutReviewVideoPath, $clearance.sourceCutOriginalVideoPath)
                            foreach ($image in @($clearance.sourceCutReviewFrameEvidence.images)) {
                                $proofPaths += [string]$image.path
                            }
                            try {
                                $sourceManifest = Get-Content -LiteralPath $clearance.sourceManifestPath -Raw | ConvertFrom-ReconstructionJson
                                $proofPaths += [string]$sourceManifest.exactSourcePhaseValidation.sourcePoseReferencePath
                            } catch {
                            }
                        }
                        foreach ($proofPath in $proofPaths) {
                            if ([string]::IsNullOrWhiteSpace([string]$proofPath)) { continue }
                            $resolvedProofPath = [IO.Path]::GetFullPath([string]$proofPath)
                            if ($resolvedProofPath.StartsWith($bakePrefix, [StringComparison]::OrdinalIgnoreCase) -and
                                (Test-Path -LiteralPath $resolvedProofPath -PathType Leaf)) {
                                $preservedFiles[$resolvedProofPath.ToLowerInvariant()] = $true
                            }
                        }
                    }
                } catch {
                    $preservedFiles = @{}
                }
            }
            foreach ($file in @(Get-ChildItem -LiteralPath $bakeRoot -File -Recurse -Force -ErrorAction SilentlyContinue)) {
                $resolvedFile = [IO.Path]::GetFullPath($file.FullName)
                if (-not $preservedFiles.ContainsKey($resolvedFile.ToLowerInvariant())) {
                    Remove-IntermediateArtifactFile -Path $resolvedFile
                }
            }
            foreach ($directory in @(Get-ChildItem -LiteralPath $bakeRoot -Directory -Recurse -Force -ErrorAction SilentlyContinue | Sort-Object { $_.FullName.Length } -Descending)) {
                if (-not (Get-ChildItem -LiteralPath $directory.FullName -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
                    Remove-Item -LiteralPath $directory.FullName -Force
                }
            }
            if (-not (Get-ChildItem -LiteralPath $bakeRoot -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
                Remove-Item -LiteralPath $bakeRoot -Force
            }
        }
    }
    foreach ($path in @($WorkItem.exercisePlanPath, $WorkItem.exerciseCandidatesPath)) {
        if (-not [string]::IsNullOrWhiteSpace($path) -and (Test-Path -LiteralPath $path)) {
            Remove-Item -LiteralPath $path -Force
        }
    }
}

function Get-SelectedOutputArtifacts {
    param([object]$WorkItem)

    # Structural completeness of a retained selection: the manifest plus one
    # consistent set of skeleton/preview/input outputs. Shared by the reuse
    # gate and the stale-policy re-audit so both judge the exact same files.
    $selectedOutputDir = Join-Path $WorkItem.exerciseWorkspace "selected"
    $selectionPath = Join-Path $selectedOutputDir "selection_manifest.json"
    if (-not (Test-Path -LiteralPath $selectionPath)) {
        return $null
    }

    $selectedFilePrefix = $WorkItem.exerciseSlug -replace "-", "_"
    $wearSkeletonFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_wear_skeleton.json" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    if ($wearSkeletonFiles.Count -eq 0) {
        return $null
    }
    foreach ($wearSkeletonFile in $wearSkeletonFiles) {
        if (-not (Test-MovementSkeletonIntegrity -Path $wearSkeletonFile.FullName)) {
            return $null
        }
    }

    $previewFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_selected_preview.webm" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    $inputFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_selected_input.mp4" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    $inputWebmFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_selected_input.webm" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    $previewHtmlFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_selected_preview.html" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    if ($previewFiles.Count -ne $wearSkeletonFiles.Count -or $previewHtmlFiles.Count -ne $wearSkeletonFiles.Count -or $inputFiles.Count -ne $wearSkeletonFiles.Count) {
        return $null
    }
    $interactivePreviewHtmlFiles = @(Get-ChildItem -LiteralPath $selectedOutputDir -Filter "$($selectedFilePrefix)*_interactive_preview.html" -File -ErrorAction SilentlyContinue | Sort-Object Name)
    return [ordered]@{
        SelectedOutputDir = $selectedOutputDir
        SelectionPath = $selectionPath
        WearSkeletonFiles = $wearSkeletonFiles
        PreviewFiles = $previewFiles
        InputFiles = $inputFiles
        InputWebmFiles = $inputWebmFiles
        PreviewHtmlFiles = $previewHtmlFiles
        InteractivePreviewHtmlFiles = $interactivePreviewHtmlFiles
    }
}

function Test-SourceSelectionClearanceCurrent {
    param(
        [object]$Selection,
        [string]$SelectedInputPath,
        [string]$ExpectedExerciseName,
        [string]$ExpectedContractSha256,
        [string]$ExpectedContractCachePath,
        [bool]$AllowRawSkip
    )

    if ($null -eq $Selection -or $null -eq $Selection.selected -or $null -eq $Selection.selected.sourceSelectionClearance) {
        return $false
    }
    $clearance = $Selection.selected.sourceSelectionClearance
    $rawSkip = $AllowRawSkip -and
        $Selection.preReconstructionSourceValidationEnabled -eq $false -and
        $Selection.preReconstructionSourceValidationExplicitlyDisabled -eq $true
    $expectedStatus = if ($rawSkip) { "not_required" } else { "cleared" }
    if ($clearance.status -ne $expectedStatus -or
        [int]$clearance.sourceSelectionPolicyVersion -ne $SourceSelectionPolicyVersion -or
        [int]$clearance.sourceSelectionClearancePolicyVersion -ne $SourceSelectionClearancePolicyVersion) {
        return $false
    }
    if ($expectedStatus -eq "cleared" -and (
        [string]::IsNullOrWhiteSpace($ExpectedExerciseName) -or
        [string]$Selection.selected.exerciseName -ine $ExpectedExerciseName -or
        [string]$clearance.reviewedExerciseName -ine $ExpectedExerciseName -or
        [string]::IsNullOrWhiteSpace($ExpectedContractSha256)
    )) {
        return $false
    }
    if ($expectedStatus -eq "cleared" -and
        [string]$clearance.exerciseMotionContractSha256 -ine $ExpectedContractSha256) {
        if ([string]::IsNullOrWhiteSpace($ExpectedContractCachePath) -or
            -not (Test-Path -LiteralPath $ExpectedContractCachePath -PathType Leaf)) { return $false }
        try {
            # The shared comparator recognizes equivalent confirmation timestamps.
            $compareCode = "import json,sys; from pathlib import Path; from exercise_motion_pkg.acceptance import source_contract_clearance_sha256,_source_manifest_contract_matches_clearance; current=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['contract']; receipt={'sourceManifestPath':sys.argv[2],'exerciseMotionContractSha256':sys.argv[3]}; print(json.dumps(source_contract_clearance_sha256(current)==sys.argv[4] and _source_manifest_contract_matches_clearance(receipt,current)))"
            $comparison = @(Invoke-PythonModule -Arguments @(
                "-c", $compareCode, $ExpectedContractCachePath,
                [string]$clearance.sourceManifestPath,
                [string]$clearance.exerciseMotionContractSha256, $ExpectedContractSha256
            ))
            if (($comparison -join '').Trim() -ne 'true') { return $false }
        } catch { return $false }
    }
    $clearancePaths = @('sourceManifestPath', 'selectedSegmentPath')
    if ($expectedStatus -eq "cleared") {
        $clearancePaths += @('sourceCutReviewVideoPath', 'sourceCutOriginalVideoPath')
    }
    foreach ($pathProperty in $clearancePaths) {
        $pathValue = [string]$clearance.$pathProperty
        if ([string]::IsNullOrWhiteSpace($pathValue) -or -not (Test-Path -LiteralPath $pathValue -PathType Leaf)) {
            return $false
        }
    }
    if ($rawSkip -and [string]::IsNullOrWhiteSpace([string]$clearance.sourcePrepReason)) {
        return $false
    }
    if (-not $rawSkip -and (
        [string]::IsNullOrWhiteSpace([string]$clearance.sourceCutReviewVideoSha256) -or
        [string]::IsNullOrWhiteSpace([string]$clearance.sourceCutOriginalVideoSha256) -or
        [string]::IsNullOrWhiteSpace([string]$clearance.sourceCutReviewFrameEvidenceSha256) -or
        $null -eq $clearance.sourceCutReviewFrameEvidence -or
        [string]$clearance.sourceCutReviewFrameEvidence.candidateId -cne [string]$clearance.authorizedCandidateId -or
        [string]::IsNullOrWhiteSpace([string]$clearance.sourceCutReviewFrameEvidence.extractionProfileSha256) -or
        @($clearance.sourceCutReviewFrameEvidence.images).Count -eq 0
    )) {
        return $false
    }
    try {
        $manifestHash = (Get-FileHash -LiteralPath $clearance.sourceManifestPath -Algorithm SHA256).Hash
        $segmentHash = (Get-FileHash -LiteralPath $clearance.selectedSegmentPath -Algorithm SHA256).Hash
        if ($manifestHash -ine [string]$clearance.sourceManifestSha256 -or
            $segmentHash -ine [string]$clearance.selectedSegmentSha256) {
            return $false
        }
        if (-not $rawSkip) {
            $sourceManifest = Get-Content -LiteralPath $clearance.sourceManifestPath -Raw | ConvertFrom-ReconstructionJson
            if ($null -eq $sourceManifest.exactSourcePhaseValidation -or
                [int]$sourceManifest.exactSourcePhaseValidation.validationPolicyVersion -ne $ExactSourcePhaseValidationPolicyVersion) {
                return $false
            }
            $reviewVideoHash = (Get-FileHash -LiteralPath $clearance.sourceCutReviewVideoPath -Algorithm SHA256).Hash
            $originalVideoHash = (Get-FileHash -LiteralPath $clearance.sourceCutOriginalVideoPath -Algorithm SHA256).Hash
            if ($reviewVideoHash -ine [string]$clearance.sourceCutReviewVideoSha256 -or
                $originalVideoHash -ine [string]$clearance.sourceCutOriginalVideoSha256) {
                return $false
            }
            foreach ($imageEvidence in @($clearance.sourceCutReviewFrameEvidence.images)) {
                $imagePath = [string]$imageEvidence.path
                if ([string]::IsNullOrWhiteSpace($imagePath) -or -not (Test-Path -LiteralPath $imagePath -PathType Leaf)) {
                    return $false
                }
                $imageHash = (Get-FileHash -LiteralPath $imagePath -Algorithm SHA256).Hash
                if ($imageHash -ine [string]$imageEvidence.sha256) { return $false }
            }
        }
        if (-not [string]::IsNullOrWhiteSpace($SelectedInputPath)) {
            if (-not (Test-Path -LiteralPath $SelectedInputPath -PathType Leaf)) { return $false }
            $selectedInputHash = (Get-FileHash -LiteralPath $SelectedInputPath -Algorithm SHA256).Hash
            if ($selectedInputHash -ine [string]$clearance.selectedSegmentSha256) { return $false }
        }
        return $true
    } catch {
        return $false
    }
}

function Get-ExpectedSourceClearanceContractSha256 {
    param([object]$WorkItem)

    # Prepared interval manifests carry the exact historical receipt hash. The
    # Python revalidation path separately proves that its retained raw contract
    # matches the current plan (including equivalent UTC timestamp offsets).
    $receiptHash = [string]$WorkItem.retainedSourceContractReceiptSha256
    if (-not [string]::IsNullOrWhiteSpace($receiptHash)) {
        return $receiptHash
    }
    return [string]$WorkItem.currentContractSha256
}

function Test-RetainedReviewBinding {
    param([object]$Marker, [object]$Artifacts)

    if (-not $Marker.selectedManifestSha256 -or
        $Marker.selectedManifestSha256 -ne (Get-FileHash -LiteralPath $Artifacts.SelectionPath -Algorithm SHA256).Hash) {
        return $false
    }
    # A rejected selection need not have an exportable skeleton.
    if ($Marker.status -ne 'valid') { return $true }
    return $Marker.artifactIdentity.skeletonSha256 -and
        $Marker.artifactIdentity.skeletonSha256 -eq (Get-FileHash -LiteralPath $Artifacts.WearSkeletonFiles[0].FullName -Algorithm SHA256).Hash
}

function Get-ExistingSelectedSummary {
    param([object]$WorkItem)

    $artifacts = Get-SelectedOutputArtifacts -WorkItem $WorkItem
    if ($null -eq $artifacts) {
        return $null
    }
    $selectedOutputDir = $artifacts.SelectedOutputDir
    $selectionPath = $artifacts.SelectionPath
    $wearSkeletonFiles = @($artifacts.WearSkeletonFiles)
    $previewFiles = @($artifacts.PreviewFiles)
    $inputFiles = @($artifacts.InputFiles)
    $inputWebmFiles = @($artifacts.InputWebmFiles)
    $previewHtmlFiles = @($artifacts.PreviewHtmlFiles)
    $interactivePreviewHtmlFiles = @($artifacts.InteractivePreviewHtmlFiles)
    $debugDir = Join-Path $selectedOutputDir "debug"
    $candidateDebugPath = Join-Path $debugDir "youtube_candidates.full.json"
    $candidateDecisionsPath = Join-Path $debugDir "candidate_decisions.jsonl"

    $selection = $null
    try {
        $selection = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-ReconstructionJson
    } catch {
        $selection = $null
    }
    $revalidationPath = Join-Path $selectedOutputDir "revalidation.json"
    $currentRevalidation = $null
    if (Test-Path -LiteralPath $revalidationPath) {
        try {
            $candidateRevalidation = Get-Content -LiteralPath $revalidationPath -Raw | ConvertFrom-ReconstructionJson
            $matchesSelection = Test-RetainedReviewBinding -Marker $candidateRevalidation -Artifacts $artifacts
            if (-not $matchesSelection) { return $null }
            if (
                $matchesSelection -and
                [int]$candidateRevalidation.selectionValidationPolicyVersion -ge $SelectionValidationPolicyVersion -and
                [int]$candidateRevalidation.sourceSelectionPolicyVersion -ge $SourceSelectionPolicyVersion
            ) {
                $currentRevalidation = $candidateRevalidation
            }
        } catch {
            return $null
        }
    }
    if ((Test-Path -LiteralPath $revalidationPath) -and $null -eq $currentRevalidation) {
        return $null
    }
    if (-not $currentRevalidation -or $currentRevalidation.status -ne "valid") {
        return $null
    }
    $bakeSelectionManifestPath = Join-Path $WorkItem.exerciseWorkspace "bake/selection_manifest.json"
    if (
        $currentRevalidation -and
        -not (Test-Path -LiteralPath $bakeSelectionManifestPath) -and
        (
            -not ($currentRevalidation.PSObject.Properties.Name -contains "retainedSelectedArtifactFallbackVersion") -or
            [int]$currentRevalidation.retainedSelectedArtifactFallbackVersion -lt $RetainedSelectedRevalidationVersion
        )
    ) {
        return $null
    }
    $selectionPolicyCurrent = $selection -and (
        $selection.PSObject.Properties.Name -contains "selectionValidationPolicyVersion"
    ) -and [int]$selection.selectionValidationPolicyVersion -ge $SelectionValidationPolicyVersion
    $sourcePolicyCurrent = $selection -and (
        $selection.PSObject.Properties.Name -contains "sourceSelectionPolicyVersion"
    ) -and [int]$selection.sourceSelectionPolicyVersion -ge $SourceSelectionPolicyVersion
    if ((-not $selectionPolicyCurrent -or -not $sourcePolicyCurrent) -and -not $currentRevalidation) {
        return $null
    }
    $manifestSelected = if ($selection -and $selection.selected) { $selection.selected } else { $null }
    $sourceClearanceStatus = if ($manifestSelected -and $manifestSelected.sourceSelectionClearance) {
        [string]$manifestSelected.sourceSelectionClearance.status
    } else { "" }
    $selectedInputPath = if ($inputFiles.Count -gt 0) { $inputFiles[0].FullName } else { "" }
    if (-not (Test-SourceSelectionClearanceCurrent -Selection $selection -SelectedInputPath $selectedInputPath -ExpectedExerciseName ([string]$WorkItem.exerciseName) -ExpectedContractSha256 (Get-ExpectedSourceClearanceContractSha256 -WorkItem $WorkItem) -ExpectedContractCachePath ([string]$WorkItem.currentContractCachePath) -AllowRawSkip $SkipPreReconstructionSourceValidation)) {
        return $null
    }
    $manifestSelectedOptions = if ($selection -and $selection.PSObject.Properties.Name -contains "selectedResults" -and $selection.selectedResults) {
        @($selection.selectedResults)
    } elseif ($manifestSelected) {
        @($manifestSelected)
    } else {
        @()
    }

    # Apply the same source, fit, render and byte-identity checks at resume
    # as at publication. A stale selection must not count as a completed job.
    $verifySelection = @'
import sys
from pathlib import Path
from scripts.build_workout_plan_movement_package import _validated_selected_movement_snapshot
manifest, skeleton = map(Path, sys.argv[1:])
_validated_selected_movement_snapshot(skeleton, {"selectionManifestPath": str(manifest)},
                                      summary_path=manifest, summary={})
'@
    & $PythonCommand -c $verifySelection $selectionPath $wearSkeletonFiles[0].FullName
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Retained movement failed current package validation: $selectionPath"
        return $null
    }
    $selectedResultOutputs = @()
    for ($index = 0; $index -lt $wearSkeletonFiles.Count; $index += 1) {
        $manifestOption = if ($index -lt $manifestSelectedOptions.Count) { $manifestSelectedOptions[$index] } else { $null }
        $selectedResultOutputs += [ordered]@{
            optionIndex = $index + 1
            label = if ($manifestOption -and $manifestOption.PSObject.Properties.Name -contains "manualSelectionLabel") { $manifestOption.manualSelectionLabel } else { "Option $($index + 1)" }
            selectedWearSkeletonPath = $wearSkeletonFiles[$index].FullName
            selectedPreviewVideoPath = if ($index -lt $previewFiles.Count) { $previewFiles[$index].FullName } else { $null }
            selectedPreviewHtmlPath = if ($index -lt $previewHtmlFiles.Count) { $previewHtmlFiles[$index].FullName } else { $null }
            selectedInteractivePreviewHtmlPath = if ($index -lt $interactivePreviewHtmlFiles.Count) { $interactivePreviewHtmlFiles[$index].FullName } else { $null }
            selectedSourceVideoPath = if ($index -lt $inputFiles.Count) { $inputFiles[$index].FullName } else { $null }
            selectedSourceVideoWebmPath = if ($index -lt $inputWebmFiles.Count) { $inputWebmFiles[$index].FullName } else { $null }
            selectedSourceVideoOriginalPath = if ($manifestOption -and $manifestOption.PSObject.Properties.Name -contains "selectedInputVideoPath") { $manifestOption.selectedInputVideoPath } else { $null }
            selectedSourceVideoMissing = $false
            selectionScore = if ($manifestOption -and $manifestOption.PSObject.Properties.Name -contains "selectionScore") { $manifestOption.selectionScore } else { $null }
            candidateTitle = if ($manifestOption -and $manifestOption.PSObject.Properties.Name -contains "candidateTitle") { $manifestOption.candidateTitle } else { $null }
        }
    }

    Write-Host ("Already have a movement for {0}." -f $WorkItem.exerciseName)

    return [ordered]@{
        exerciseId = $WorkItem.exerciseId
        exerciseName = $WorkItem.exerciseName
        status = "completed"
        reusedExistingSelected = $true
        error = $null
        candidateCount = $WorkItem.candidateCount
        excludeCandidateJsonPaths = $WorkItem.excludeCandidateJsonPaths
        candidatesJsonPath = $null
        selectionManifestPath = $selectionPath
        logPath = $WorkItem.logPath
        selectedWearSkeletonPath = $wearSkeletonFiles[0].FullName
        selectedPreviewVideoPath = if ($previewFiles.Count -gt 0) { $previewFiles[0].FullName } else { $null }
        selectedInteractivePreviewHtmlPath = if ($interactivePreviewHtmlFiles.Count -gt 0) { $interactivePreviewHtmlFiles[0].FullName } else { $null }
        selectedSourceVideoPath = if ($inputFiles.Count -gt 0) { $inputFiles[0].FullName } else { $null }
        selectedSourceVideoWebmPath = if ($inputWebmFiles.Count -gt 0) { $inputWebmFiles[0].FullName } else { $null }
        selectedSourceVideoOriginalPath = if ($manifestSelected -and $manifestSelected.PSObject.Properties.Name -contains "selectedInputVideoPath") { $manifestSelected.selectedInputVideoPath } else { $null }
        selectedSourceVideoMissing = $false
        selectedResults = $selectedResultOutputs
        selectedCandidateDebugPath = if (Test-Path -LiteralPath $candidateDebugPath) { $candidateDebugPath } else { $null }
        selectedCandidateDecisionsPath = if (Test-Path -LiteralPath $candidateDecisionsPath) { $candidateDecisionsPath } else { $null }
    }
}

function Test-SelectionNeedsPolicyReaudit {
    param([object]$WorkItem)

    # A retained selection can be structurally complete yet carry session
    # state written by older code (policy-version markers, audit checksums,
    # fallback-version stamps). Reuse must not silently discard that work: the
    # stale state means "re-audit under the current policy", not "no
    # selection". This mirrors Get-ExistingSelectedSummary's gate and asks for
    # a re-audit exactly when that gate would reject on stale session state;
    # an explicit prior verdict (invalid / needs review) always stands.
    $artifacts = Get-SelectedOutputArtifacts -WorkItem $WorkItem
    if ($null -eq $artifacts) {
        return $false
    }
    try {
        $selection = Get-Content -LiteralPath $artifacts.SelectionPath -Raw | ConvertFrom-ReconstructionJson
    } catch {
        return $false
    }
    $manifestCurrent = ($selection.PSObject.Properties.Name -contains "selectionValidationPolicyVersion") -and
        [int]$selection.selectionValidationPolicyVersion -ge $SelectionValidationPolicyVersion
    $revalidationPath = Join-Path $artifacts.SelectedOutputDir "revalidation.json"
    if (-not (Test-Path -LiteralPath $revalidationPath)) {
        return $true
    }
    try {
        $marker = Get-Content -LiteralPath $revalidationPath -Raw | ConvertFrom-ReconstructionJson
        $shaOk = Test-RetainedReviewBinding -Marker $marker -Artifacts $artifacts
        if (-not $shaOk) {
            return $true
        }
        $markerCurrent = ($marker.PSObject.Properties.Name -contains "selectionValidationPolicyVersion") -and
            [int]$marker.selectionValidationPolicyVersion -ge $SelectionValidationPolicyVersion
        $sourceMarkerCurrent = ($marker.PSObject.Properties.Name -contains "sourceSelectionPolicyVersion") -and
            [int]$marker.sourceSelectionPolicyVersion -ge $SourceSelectionPolicyVersion
        if ("$($marker.status)" -in @("invalid", "needs_manual_review")) {
            # A retained negative verdict is terminal only for the policies
            # that produced it. When either owner policy changes, rerun the
            # bounded retained-artifact audit before deciding whether the
            # old rejection still applies.
            if ($markerCurrent -and $sourceMarkerCurrent) {
                return $false
            }
            return $true
        }
        if (-not $sourceMarkerCurrent) {
            return $true
        }
        if ($markerCurrent -and "$($marker.status)" -ne "valid") {
            return $true
        }
        $bakeSelectionManifestPath = Join-Path $WorkItem.exerciseWorkspace "bake/selection_manifest.json"
        if (
            $markerCurrent -and
            -not (Test-Path -LiteralPath $bakeSelectionManifestPath) -and
            (
                -not ($marker.PSObject.Properties.Name -contains "retainedSelectedArtifactFallbackVersion") -or
                [int]$marker.retainedSelectedArtifactFallbackVersion -lt $RetainedSelectedRevalidationVersion
            )
        ) {
            return $true
        }
        $sourceManifestCurrent = ($selection.PSObject.Properties.Name -contains "sourceSelectionPolicyVersion") -and
            [int]$selection.sourceSelectionPolicyVersion -ge $SourceSelectionPolicyVersion
        if ((-not $manifestCurrent -and -not $markerCurrent) -or
            (-not $sourceManifestCurrent -and -not $sourceMarkerCurrent)) {
            return $true
        }
        $selected = $selection.selected
        $clearanceStatus = if ($selected -and $selected.sourceSelectionClearance) {
            [string]$selected.sourceSelectionClearance.status
        } else { "" }
        $inputPath = if ($artifacts.InputFiles.Count -gt 0) { $artifacts.InputFiles[0].FullName } else { "" }
        if (-not (Test-SourceSelectionClearanceCurrent -Selection $selection -SelectedInputPath $inputPath -ExpectedExerciseName ([string]$WorkItem.exerciseName) -ExpectedContractSha256 (Get-ExpectedSourceClearanceContractSha256 -WorkItem $WorkItem) -ExpectedContractCachePath ([string]$WorkItem.currentContractCachePath) -AllowRawSkip $SkipPreReconstructionSourceValidation)) {
            return $true
        }
        return $false
    } catch {
        return $true
    }
}

function Invoke-SelectionPolicyReaudit {
    param([string[]]$ExerciseSlugs)

    # Refresh stale selection session state by re-auditing the retained
    # artifacts under the current quality policy (the shared library
    # revalidation flow). Never reuse stale markers after an audit failure.
    $reportPath = Join-Path $resolvedWorkspaceRoot "exercise_library_reuse_revalidation_report.json"
    Write-Host ("Revalidating {0} retained selection(s) under the current quality policy before reuse." -f $ExerciseSlugs.Count)
    $reauditArguments = [string[]]@(
        "-m", "exercise_motion_pkg.cli", "revalidate-library-workspace",
        "--workspace-root", $resolvedWorkspaceRoot,
        "--exercise-library-json", $definitionEffectivePlanPath,
        "--out-json", $reportPath,
        "--selected-artifacts-only"
    )
    if (-not [string]::IsNullOrWhiteSpace($EquipmentJson)) {
        $reauditArguments += @("--equipment-json", $EquipmentJson)
    }
    foreach ($exerciseSlug in $ExerciseSlugs) {
        $reauditArguments += @("--only-exercise-slug", $exerciseSlug)
    }
    & $PythonCommand @reauditArguments
    $reauditExitCode = $LASTEXITCODE
    if ((Test-MotionRunCancelRequested) -or $reauditExitCode -eq 130) {
        Write-MotionInterruptReceived
        exit 130
    }
    if ($reauditExitCode -ne 0) {
        throw ("Selection re-audit failed with code {0}; retained artifacts preserved, reuse blocked." -f $reauditExitCode)
    }
}

function Resume-YieldedDiscovery {
    param([object]$WorkItem, [object]$PendingQueue)

    $payload = Get-Content -LiteralPath $WorkItem.exerciseCandidatesPath -Raw | ConvertFrom-ReconstructionJson
    $turn = @($payload.exercises)[0].candidateExpansion.discoveryTurn
    if ($turn.stopReason -ne 'scheduler_yield') { return $false }

    # Keep the original allowance across scheduler pauses. Starting a new
    # process must not grant another full candidate or time budget.
    $limits = @{
        '--discovery-candidate-budget' = if ([int]$turn.candidateBudget -gt 0) {
            [Math]::Max(0, [int]$turn.candidateBudget - [int]$turn.reviewedThisTurn)
        } else { 0 }
        '--discovery-time-budget-seconds' = if ([double]$turn.timeBudgetSeconds -gt 0) {
            [double]$turn.remainingTimeSeconds
        } else { 0 }
    }
    if (([int]$turn.candidateBudget -gt 0 -and $limits['--discovery-candidate-budget'] -le 0) -or
        ([double]$turn.timeBudgetSeconds -gt 0 -and $limits['--discovery-time-budget-seconds'] -le 0)) {
        return $false
    }
    $arguments = [string[]]@($WorkItem.discoveryArgs)
    foreach ($name in $limits.Keys) {
        $position = [Array]::IndexOf($arguments, $name)
        if ($position -lt 0 -or $position + 1 -ge $arguments.Length) {
            throw "Missing discovery budget argument: $name"
        }
        $arguments[$position + 1] = ([double]$limits[$name]).ToString('G', [Globalization.CultureInfo]::InvariantCulture)
    }
    $WorkItem.discoveryArgs = $arguments
    $WorkItem.discoveryArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $arguments
    $WorkItem.discoverySemanticArgumentsSha256 = Get-DiscoverySemanticArgumentArraySha256 -Arguments $arguments
    $PendingQueue.Enqueue($WorkItem)
    return $true
}

function Set-CommandArgumentValue {
    param([string[]]$Arguments, [string]$Name, [string]$Value)
    $updated = [System.Collections.Generic.List[string]]::new()
    $replaced = $false
    for ($index = 0; $index -lt $Arguments.Count; $index += 1) {
        if ($Arguments[$index] -eq $Name) {
            $updated.Add($Name)
            $updated.Add($Value)
            $replaced = $true
            $index += 1
            continue
        }
        $updated.Add($Arguments[$index])
    }
    if (-not $replaced) { $updated.Add($Name); $updated.Add($Value) }
    return [string[]]$updated.ToArray()
}

function Get-RecoverySuitableTarget {
    # The suitable target counts videos, and videos already attempted are still counted as suitable by
    # discovery. A cap on the target therefore has to bound the NEW suitable videos a recovery turn may
    # add, not the absolute count: an absolute cap of 1 makes the failed video satisfy the target and
    # the turn reviews nothing (observed: reviewedThisTurn 0 with 96 candidates and 900 s available).
    param([int]$CurrentTarget, [int]$AttemptedVideoCount, [int]$MaxNewSuitableVideos)
    $target = [Math]::Max($CurrentTarget, $AttemptedVideoCount + 1)
    if ($MaxNewSuitableVideos -gt 0) {
        $target = [Math]::Min($target, $AttemptedVideoCount + $MaxNewSuitableVideos)
    }
    return $target
}

function Set-BoundedSourceRecoveryDiscovery {
    param(
        [object]$WorkItem,
        [object]$WaveState,
        [int]$CandidateBudget,
        [double]$TimeBudgetSeconds
    )

    $reviewedCandidates = [int](Get-ObjectProperty -Object $WorkItem -Name 'discoveryCandidatesReviewed')
    $retryCount = if ($WorkItem.PSObject.Properties.Name -contains 'sourceDiscoveryRetryCount') {
        [int]$WorkItem.sourceDiscoveryRetryCount
    } else { 0 }
    $lastTurnReviewed = [int](Get-ObjectProperty -Object $WorkItem -Name 'lastDiscoveryTurnReviewed')
    $remainingCandidateBudget = if ($CandidateBudget -gt 0) {
        [Math]::Max(0, $CandidateBudget - $reviewedCandidates)
    } else { 0 }
    if (($CandidateBudget -gt 0 -and $remainingCandidateBudget -le 0) -or
        ($retryCount -gt 0 -and $lastTurnReviewed -le 0)) {
        return $false
    }

    # Candidate keys include the exact source window. Keep these keys out of
    # the next ranked manifest without excluding other windows from the same
    # video, which may still contain usable evidence.
    if ($null -ne $WaveState) {
        Write-CanonicalSourceTurnCursor `
            -WorkItem $WorkItem `
            -WaveState $WaveState `
            -Transition 'bounded_source_discovery'
    }
    $persistedAttemptVideoCount = 0
    $resumePath = Join-Path $WorkItem.bakeWorkspace 'source_turn_resume.json'
    if (Test-Path -LiteralPath $resumePath -PathType Leaf) {
        try {
            $resume = Get-Content -LiteralPath $resumePath -Raw | ConvertFrom-Json
            $persistedAttemptVideoCount = @($resume.attemptedVideoIds |
                Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } |
                Sort-Object -Unique).Count
        } catch {
            $persistedAttemptVideoCount = 0
        }
    }
    $arguments = [string[]]$WorkItem.discoveryArgs
    $recoveryCandidateBudget = if ($CandidateBudget -gt 0) { $remainingCandidateBudget } else { 0 }
    $arguments = Set-CommandArgumentValue -Arguments $arguments -Name '--discovery-candidate-budget' -Value "$recoveryCandidateBudget"
    $arguments = Set-CommandArgumentValue -Arguments $arguments -Name '--discovery-time-budget-seconds' -Value "$TimeBudgetSeconds"
    $WorkItem.discoveryArgs = $arguments
    $WorkItem.discoveryArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $arguments
    $WorkItem.discoverySemanticArgumentsSha256 = Get-DiscoverySemanticArgumentArraySha256 -Arguments $arguments
    # Suitable discovery counts videos, so only distinct failed videos advance
    # its target. Exact window keys remain the exclusion unit. A no-winner
    # discovery turn has no failed video to replace. Preserve the cap.
    $maxSuitableTarget = Get-ObjectProperty `
        -Object $WorkItem `
        -Name 'maxCandidateReviewTargetSuitableCount'
    $nextSuitableTarget = Get-RecoverySuitableTarget `
        -CurrentTarget ([int]$WorkItem.candidateReviewTargetSuitableCount) `
        -AttemptedVideoCount $persistedAttemptVideoCount `
        -MaxNewSuitableVideos $(if ($null -ne $maxSuitableTarget) { [int]$maxSuitableTarget } else { 0 })
    $WorkItem.candidateReviewTargetSuitableCount = $nextSuitableTarget
    $retryCount = if ($WorkItem.PSObject.Properties.Name -contains 'sourceDiscoveryRetryCount') {
        [int]$WorkItem.sourceDiscoveryRetryCount
    } else { 0 }
    if ($WorkItem.PSObject.Properties.Name -contains 'sourceDiscoveryRetryCount') {
        $WorkItem.sourceDiscoveryRetryCount = $retryCount + 1
    } else {
        $WorkItem | Add-Member -NotePropertyName sourceDiscoveryRetryCount -NotePropertyValue ($retryCount + 1)
    }
    return $true
}

function Add-DiscoveryTurnUsage {
    param([object]$WorkItem)

    if (-not (Test-Path -LiteralPath $WorkItem.exerciseCandidatesPath)) { return }
    try {
        $manifest = Get-Content -LiteralPath $WorkItem.exerciseCandidatesPath -Raw | ConvertFrom-Json
        $turn = $manifest.exercises[0].candidateExpansion.discoveryTurn
        if (-not $turn) { return }
        $reviewed = [int](Get-ObjectProperty -Object $turn -Name 'reviewedThisTurn')
        $WorkItem.discoveryCandidatesReviewed = [int]$WorkItem.discoveryCandidatesReviewed + $reviewed
        $WorkItem.lastDiscoveryTurnReviewed = $reviewed
    } catch {
        # The current turn's budget remains enforceable when an older manifest lacks turn telemetry.
        return
    }
}

function Start-InitialDiscoveryJob {
    param([object]$WorkItem)

    $yieldRequestPath = Join-Path (Split-Path -Parent $WorkItem.exerciseCandidatesPath) 'discovery_yield.request'
    if (Test-Path -LiteralPath $yieldRequestPath) { Remove-Item -LiteralPath $yieldRequestPath -Force }
    Write-Host ("Finding a source for {0}." -f $WorkItem.exerciseName)
    $job = Start-Job -InitializationScript $script:ReconstructionJobInitialization -Name "discover-$($WorkItem.exerciseSlug)" -ScriptBlock {
        param(
            [string]$PythonCommand,
            [string[]]$DiscoveryArguments,
            [string]$LogPath,
            [string]$CandidatesPath,
            [int]$InitialTargetSuitableCount,
            [int]$MaxTargetSuitableCount,
            [int]$BaseMaxCandidates,
            [int]$BaseVisionCandidates,
            [string]$ArgumentsSha256,
            [string]$SemanticArgumentsSha256,
            [string]$ExercisePlanSha256,
            [string]$EquipmentSha256,
            [int]$StagePolicyVersion
        )

        $ErrorActionPreference = "Continue"

        function Set-ArgumentValue {
            param(
                [string[]]$Arguments,
                [string]$Name,
                [string]$Value
            )
            $result = @()
            $found = $false
            for ($index = 0; $index -lt $Arguments.Count; $index += 1) {
                $argument = $Arguments[$index]
                if ($argument -eq $Name) {
                    $result += @($Name, $Value)
                    $found = $true
                    $index += 1
                    continue
                }
                $result += $argument
            }
            if (-not $found) {
                $result += @($Name, $Value)
            }
            return [string[]]$result
        }

        function Get-CandidateCounts {
            param([string]$Path)
            $candidateCount = 0
            $recommendedCount = 0
            if (Test-Path -LiteralPath $Path) {
                try {
                    $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
                    foreach ($exercise in @($payload.exercises)) {
                        foreach ($item in @($exercise.candidates)) {
                            $candidateCount += 1
                            if ("$($item.status)".ToLowerInvariant() -eq "recommended") {
                                $recommendedCount += 1
                            }
                        }
                    }
                } catch {
                    $candidateCount = 0
                    $recommendedCount = 0
                }
            }
            return [pscustomobject]@{
                candidateCount = $candidateCount
                recommendedCount = $recommendedCount
            }
        }

        function Get-InitialDiscoveryAttemptLog {
            param([string]$Path, [int]$StartCharacter)
            $contents = [System.IO.File]::ReadAllText($Path)
            $offset = [Math]::Min([Math]::Max(0, $StartCharacter), $contents.Length)
            return $contents.Substring($offset)
        }

        function Get-InitialDiscoveryRetryPolicy {
            param([string]$LogTail, [int]$MaxTransientAttempts, [int]$MaxRecoverableVlmAttempts)
            $isTransientServerStartupFailure = $LogTail -match "llama-server did not become healthy"
            $isTransientPythonSourceLoadFailure = $LogTail -match "(?m)(SyntaxError|IndentationError):"
            # Match only Python's recoverable timeout/transport wrappers and retryable HTTP statuses.
            $isRecoverableVlmFailure = $LogTail -match (
                "(?m)CriticalVlmInteractionError: Critical VLM (timeout|transport failure)\b|" +
                "CriticalVlmInteractionError: Critical VLM HTTP failure .*status=(408|409|425|429|5\d\d)\b"
            )
            $maximumAttempts = if ($isTransientServerStartupFailure -or $isRecoverableVlmFailure) {
                if ($isTransientServerStartupFailure) { $MaxTransientAttempts } else { $MaxRecoverableVlmAttempts }
            } elseif ($isTransientPythonSourceLoadFailure) {
                2
            } else {
                1
            }
            $reason = if ($isTransientServerStartupFailure) {
                "transient llama-server startup failure"
            } elseif ($isRecoverableVlmFailure) {
                "recoverable VLM interaction failure"
            } elseif ($isTransientPythonSourceLoadFailure) {
                "transient Python source-load failure"
            } else {
                $null
            }
            return [pscustomobject]@{ maximumAttempts = $maximumAttempts; reason = $reason }
        }

        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogPath) | Out-Null
        "[$(Get-Date -Format o)] initial discovery stage started" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        $targetSuitableCount = [Math]::Max(1, $InitialTargetSuitableCount)
        $attemptMaxCandidates = [Math]::Max($BaseMaxCandidates, $targetSuitableCount)
        $attemptVisionCandidates = [Math]::Max($BaseVisionCandidates, $targetSuitableCount)
        $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $DiscoveryArguments -Name "--candidate-review-target-suitable-count" -Value "$targetSuitableCount"
        $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $attemptDiscoveryArgs -Name "--max-candidates" -Value "$attemptMaxCandidates"
        $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $attemptDiscoveryArgs -Name "--vision-candidates-per-exercise" -Value "$attemptVisionCandidates"

        $maxTransientServerAttempts = 3
        $maxRecoverableVlmAttempts = 2
        $discoveryAttempts = @()
        $discoverySeconds = 0.0
        $definitionReviewReason = $null
        for ($attemptIndex = 1; $attemptIndex -le $maxTransientServerAttempts; $attemptIndex += 1) {
            "[$(Get-Date -Format o)] initial discovery attempt $attemptIndex started; target suitable candidates $targetSuitableCount" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
            $attemptLogStartCharacter = [System.IO.File]::ReadAllText($LogPath).Length
            & $PythonCommand @attemptDiscoveryArgs *>> $LogPath
            $exitCode = $LASTEXITCODE
            if ($exitCode -eq 0 -and (Test-Path -LiteralPath $CandidatesPath)) {
                try {
                    $candidatePayload = Get-Content -LiteralPath $CandidatesPath -Raw | ConvertFrom-ReconstructionJson
                    $definitionEntry = @($candidatePayload.exercises | Where-Object { $_.status -eq "needs_definition_review" } | Select-Object -First 1)
                    if ($definitionEntry.Count -gt 0) {
                        $definitionReviewReason = [string]$definitionEntry[0].reason
                    } elseif ($candidatePayload.status -eq "needs_definition_review") {
                        $definitionReviewReason = [string]$candidatePayload.reason
                    }
                    $candidatePayload | Add-Member -NotePropertyName wrapperDiscoverySignature -NotePropertyValue ([pscustomobject]@{
                        schemaVersion = 1
                        policyVersion = $StagePolicyVersion
                        completedAt = (Get-Date).ToUniversalTime().ToString("o")
                        argumentsSha256 = $ArgumentsSha256
                        semanticArgumentsSha256 = $SemanticArgumentsSha256
                        exercisePlanSha256 = $ExercisePlanSha256
                        equipmentSha256 = if ([string]::IsNullOrWhiteSpace($EquipmentSha256)) { $null } else { $EquipmentSha256 }
                    }) -Force
                    $temporaryCandidatesPath = "$CandidatesPath.tmp"
                    $candidatePayload | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryCandidatesPath -Encoding UTF8
                    Move-Item -Force -LiteralPath $temporaryCandidatesPath -Destination $CandidatesPath
                } catch {
                    "[$(Get-Date -Format o)] discovery completion signature write failed: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    $exitCode = 1
                }
            }
            $stopwatch.Stop()
            $elapsedSeconds = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 3)
            $discoverySeconds = [Math]::Round(($discoverySeconds + $elapsedSeconds), 3)
            $counts = Get-CandidateCounts -Path $CandidatesPath
            "[$(Get-Date -Format o)] initial discovery attempt $attemptIndex finished with exit code $exitCode; recommended $($counts.recommendedCount), candidates $($counts.candidateCount), elapsed ${elapsedSeconds}s" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            $discoveryAttempts += [ordered]@{
                attemptIndex = $attemptIndex
                stage = "initial_discovery"
                exitCode = $exitCode
                targetSuitableCount = $targetSuitableCount
                candidateCount = $counts.candidateCount
                recommendedCount = $counts.recommendedCount
                elapsedSeconds = $elapsedSeconds
            }
            if ($exitCode -eq 0) {
                break
            }
            $attemptLog = Get-InitialDiscoveryAttemptLog -Path $LogPath -StartCharacter $attemptLogStartCharacter
            $retryPolicy = Get-InitialDiscoveryRetryPolicy -LogTail $attemptLog -MaxTransientAttempts $maxTransientServerAttempts -MaxRecoverableVlmAttempts $maxRecoverableVlmAttempts
            if ($attemptIndex -ge $retryPolicy.maximumAttempts) {
                break
            }
            "[$(Get-Date -Format o)] retrying initial discovery after $($retryPolicy.reason)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            Start-Sleep -Seconds 5
        }
        [pscustomobject]@{
            exitCode = $exitCode
            stage = "initial_discovery"
            logPath = $LogPath
            candidateCount = $counts.candidateCount
            recommendedCount = $counts.recommendedCount
            definitionReviewReason = $definitionReviewReason
            discoverySeconds = $discoverySeconds
            attempts = $discoveryAttempts
            attemptIndex = $discoveryAttempts.Count
            targetSuitableCount = $targetSuitableCount
        }
    } -ArgumentList $PythonCommand, ([string[]]$WorkItem.discoveryArgs), $WorkItem.logPath, $WorkItem.exerciseCandidatesPath, $WorkItem.candidateReviewTargetSuitableCount, $WorkItem.maxCandidateReviewTargetSuitableCount, $WorkItem.maxCandidates, $WorkItem.visionCandidatesPerExercise, $WorkItem.discoveryArgumentsSha256, $WorkItem.discoverySemanticArgumentsSha256, $WorkItem.exercisePlanSha256, $WorkItem.equipmentSha256, $discoveryStagePolicyVersion
    $job | Add-Member -MemberType NoteProperty -Name WorkItem -Value $WorkItem
    return $job
}

function Start-CandidatePrefetchJob {
    param([object]$WorkItem)

    $job = Start-Job -InitializationScript $script:ReconstructionJobInitialization -Name "prefetch-$($WorkItem.exerciseSlug)" -ScriptBlock {
        param(
            [string]$PythonCommand,
            [string[]]$PrefetchArguments,
            [string]$LogPath,
            [string]$PrefetchPath,
            [string]$ArgumentsSha256,
            [string]$ExercisePlanSha256,
            [string]$EquipmentSha256
        )

        $ErrorActionPreference = "Continue"
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogPath) | Out-Null
        "[$(Get-Date -Format o)] CPU/network candidate prefetch started" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
        & $PythonCommand @PrefetchArguments *>> $LogPath
        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 0 -and (Test-Path -LiteralPath $PrefetchPath)) {
            try {
                $prefetchPayload = Get-Content -LiteralPath $PrefetchPath -Raw | ConvertFrom-ReconstructionJson
                $prefetchPayload | Add-Member -NotePropertyName wrapperPrefetchSignature -NotePropertyValue ([pscustomobject]@{
                    schemaVersion = 1
                    argumentsSha256 = $ArgumentsSha256
                    exercisePlanSha256 = $ExercisePlanSha256
                    equipmentSha256 = if ([string]::IsNullOrWhiteSpace($EquipmentSha256)) { $null } else { $EquipmentSha256 }
                }) -Force
                $temporaryPrefetchPath = "$PrefetchPath.tmp"
                $prefetchPayload | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryPrefetchPath -Encoding UTF8
                Move-Item -Force -LiteralPath $temporaryPrefetchPath -Destination $PrefetchPath
            } catch {
                "[$(Get-Date -Format o)] candidate prefetch signature write failed: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                $exitCode = 1
            }
        }
        $stopwatch.Stop()
        $elapsedSeconds = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 3)
        "[$(Get-Date -Format o)] CPU/network candidate prefetch finished with exit code $exitCode; elapsed ${elapsedSeconds}s" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        [pscustomobject]@{
            exitCode = $exitCode
            stage = "candidate_prefetch"
            prefetchSeconds = $elapsedSeconds
        }
    } -ArgumentList $PythonCommand, ([string[]]$WorkItem.prefetchArgs), $WorkItem.logPath, $WorkItem.prefetchPath, $WorkItem.prefetchArgumentsSha256, $WorkItem.exercisePlanSha256, $WorkItem.equipmentSha256
    $job | Add-Member -MemberType NoteProperty -Name WorkItem -Value $WorkItem
    return $job
}

function Start-SourceDownloadJob {
    param(
        [object]$WorkItem,
        [string[]]$Arguments,
        [ValidateSet("primary", "fallback")]
        [string]$Kind
    )

    $sourceDownloadLogPath = if ($Kind -eq "primary") {
        $WorkItem.primarySourceDownloadLogPath
    } else {
        $WorkItem.fallbackSourceDownloadLogPath
    }
    $reportPath = if ($Kind -eq "primary") {
        $WorkItem.sourceDownloadReportPath
    } else {
        $WorkItem.fallbackSourceDownloadReportPath
    }
    $argumentsSha256 = if ($Kind -eq "primary") {
        $WorkItem.primarySourceDownloadArgumentsSha256
    } else {
        $WorkItem.fallbackSourceDownloadArgumentsSha256
    }
    $job = Start-Job -InitializationScript $script:ReconstructionJobInitialization -Name "source-download-$Kind-$($WorkItem.exerciseSlug)" -ScriptBlock {
        param(
            [string]$PythonCommand,
            [string[]]$SourceDownloadArguments,
            [string]$LogPath,
            [string]$DownloadKind,
            [string]$ReportPath,
            [string]$CandidatesPath,
            [string]$ArgumentsSha256,
            [string]$ExercisePlanSha256,
            [string]$EquipmentSha256,
            [int]$StagePolicyVersion
        )

        $ErrorActionPreference = "Continue"
        "[$(Get-Date -Format o)] $DownloadKind full-source download prefetch started" | Set-Content -LiteralPath $LogPath -Encoding UTF8
        $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
        & $PythonCommand @SourceDownloadArguments *>> $LogPath
        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 0 -and (Test-Path -LiteralPath $ReportPath) -and (Test-Path -LiteralPath $CandidatesPath)) {
            try {
                $sourcePayload = Get-Content -LiteralPath $ReportPath -Raw | ConvertFrom-ReconstructionJson
                $candidateSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $CandidatesPath).Hash.ToLowerInvariant()
                $sourcePayload | Add-Member -NotePropertyName wrapperSourceDownloadSignature -NotePropertyValue ([pscustomobject]@{
                    schemaVersion = 1
                    policyVersion = $StagePolicyVersion
                    kind = $DownloadKind
                    completedAt = (Get-Date).ToUniversalTime().ToString("o")
                    argumentsSha256 = $ArgumentsSha256
                    exercisePlanSha256 = $ExercisePlanSha256
                    equipmentSha256 = if ([string]::IsNullOrWhiteSpace($EquipmentSha256)) { $null } else { $EquipmentSha256 }
                    candidatesSha256 = $candidateSha256
                }) -Force
                $temporaryReportPath = "$ReportPath.tmp"
                $sourcePayload | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryReportPath -Encoding UTF8
                Move-Item -Force -LiteralPath $temporaryReportPath -Destination $ReportPath
            } catch {
                "[$(Get-Date -Format o)] $DownloadKind source-download completion signature write failed: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                $exitCode = 1
            }
        }
        $stopwatch.Stop()
        $elapsedSeconds = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 3)
        "[$(Get-Date -Format o)] $DownloadKind full-source download prefetch finished with exit code $exitCode; elapsed ${elapsedSeconds}s" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        [pscustomobject]@{
            exitCode = $exitCode
            stage = "source_download_prefetch"
            sourceDownloadSeconds = $elapsedSeconds
            logPath = $LogPath
        }
    } -ArgumentList $PythonCommand, ([string[]]$Arguments), $sourceDownloadLogPath, $Kind, $reportPath, $WorkItem.exerciseCandidatesPath, $argumentsSha256, $WorkItem.exercisePlanSha256, $WorkItem.equipmentSha256, $sourceDownloadStagePolicyVersion
    $job | Add-Member -MemberType NoteProperty -Name WorkItem -Value $WorkItem
    $job | Add-Member -MemberType NoteProperty -Name DownloadKind -Value $Kind
    return $job
}

function Test-CandidatePrefetchReady {
    param([object]$WorkItem)

    if (-not (Test-Path -LiteralPath $WorkItem.prefetchPath)) {
        return $false
    }
    try {
        $payload = Get-Content -LiteralPath $WorkItem.prefetchPath -Raw | ConvertFrom-ReconstructionJson
        if ($payload.kind -ne "youtube_candidate_prefetch") {
            return $false
        }
        if ("$($payload.sourcePlanSha256)".ToLowerInvariant() -ne $WorkItem.exercisePlanSha256) {
            return $false
        }
        $signature = $payload.wrapperPrefetchSignature
        if ($null -eq $signature -or [int]$signature.schemaVersion -ne 1) {
            return $false
        }
        if ("$($signature.argumentsSha256)".ToLowerInvariant() -ne $WorkItem.prefetchArgumentsSha256) {
            return $false
        }
        if ("$($signature.exercisePlanSha256)".ToLowerInvariant() -ne $WorkItem.exercisePlanSha256) {
            return $false
        }
        $cachedEquipmentHash = "$($signature.equipmentSha256)".ToLowerInvariant()
        if ($cachedEquipmentHash -ne $WorkItem.equipmentSha256) {
            return $false
        }
        return $true
    } catch {
        return $false
    }
}

function Test-DiscoveryStageReady {
    param([object]$WorkItem, [object]$Payload)

    if (-not (Test-Path -LiteralPath $WorkItem.exerciseCandidatesPath)) {
        return $false
    }
    try {
        if ($null -eq $Payload) {
            $Payload = Get-Content -LiteralPath $WorkItem.exerciseCandidatesPath -Raw | ConvertFrom-ReconstructionJson
        }
        $signature = $payload.wrapperDiscoverySignature
        if ($null -eq $signature -or [int]$signature.schemaVersion -ne 1) {
            return $false
        }
        $semanticHashProperty = $signature.PSObject.Properties['semanticArgumentsSha256']
        $argumentsMatch = if ($null -ne $semanticHashProperty) {
            -not [string]::IsNullOrWhiteSpace([string]$WorkItem.discoverySemanticArgumentsSha256) -and
                "$($signature.semanticArgumentsSha256)".ToLowerInvariant() -eq $WorkItem.discoverySemanticArgumentsSha256
        } else {
            "$($signature.argumentsSha256)".ToLowerInvariant() -eq $WorkItem.discoveryArgumentsSha256
        }
        if (-not $argumentsMatch -and $splitDiscoveryTurns) {
            # A retained single-turn receipt must still match every original
            # argument, including the previous default vision worker count.
            $priorArgs = Set-CommandArgumentValue $WorkItem.discoveryArgs '--vision-llm-workers' "$llamaParallelSlots"
            $argumentsMatch = if ($null -ne $semanticHashProperty) {
                $signature.semanticArgumentsSha256 -eq (Get-DiscoverySemanticArgumentArraySha256 -Arguments $priorArgs)
            } else {
                $signature.argumentsSha256 -eq (Get-ArgumentArraySha256 -Arguments $priorArgs)
            }
        }
        if ($null -ne (Get-DefinitionReviewReason -Payload $Payload)) {
            $definitionFailure = @($Payload.exercises | Where-Object {
                $_.status -eq "needs_definition_review"
            } | Select-Object -First 1)
            if ($definitionFailure.Count -eq 0 -and $Payload.status -eq "needs_definition_review") {
                $definitionFailure = @($Payload)
            }
            $failedContract = if ($definitionFailure.Count -gt 0) {
                $definitionFailure[0].exerciseMotionContract
            } else { $null }
            # Reopen only the old unresolved-authority verdict that current
            # plan preflight can repair from an exact approved definition.
            if (
                $WorkItem.definitionReadinessStatus -eq "ready" -and
                $definitionFailure.Count -gt 0 -and
                $definitionFailure[0].reason -eq "target_action_definition_unresolved" -and
                $failedContract.actionDefinitionAuthority -notin @("structured_definition", "trusted")
            ) {
                return $false
            }
        return (
            [int]$signature.policyVersion -eq $discoveryStagePolicyVersion -and
            $argumentsMatch -and
                "$($signature.exercisePlanSha256)".ToLowerInvariant() -eq $WorkItem.exercisePlanSha256 -and
                "$($signature.equipmentSha256)".ToLowerInvariant() -eq $WorkItem.equipmentSha256
            )
        }
        # Version 4 allows a reviewed shared grip to override the one-arm default.
        # Re-review affected discovery only; leave retained source files intact.
        $hasSingleDumbbellTarget = @($payload.exercises | Where-Object {
            $_.exerciseName -match '^Single[\s_-]+Dumbbell[\s_-]'
        }).Count -gt 0
        $hasReviewedGrip = @($payload.exercises | Where-Object {
            $_.exerciseMotionContract.motionContext.exerciseDefinition.definingAction -match 'both hands|two hands|two[- ]handed'
        }).Count -gt 0
        $gripPolicy = if ($hasReviewedGrip) { 4 } else { 3 }
        if ($hasSingleDumbbellTarget -and [int]$payload.ranking.singleDumbbellNamingPolicyVersion -lt $gripPolicy) {
            return $false
        }
        # Revisit old all-rejected discovery under the bounded contradiction
        # policy. Successful source sets and downstream artifacts remain reusable.
        $hasRecommendedCandidate = Test-HasIdentityReviewedRecommendedCandidate `
            -CandidatesPath $WorkItem.exerciseCandidatesPath -Payload $payload
        if ($hasRecommendedCandidate -and @($payload.exercises | Where-Object {
            $_.exerciseMotionContract.groundContactMode -eq "continuous"
        }).Count -gt 0) {
            $replace = & $PythonCommand -c "import sys; from exercise_motion_pkg.pose_prefilter import retained_discovery_needs_support_replacement as check; print(int(check(sys.argv[1])))" $WorkItem.exerciseCandidatesPath
            if ($LASTEXITCODE -ne 0 -or "$replace" -ne "0") { return $false }
        }
        $hasStaticHold = @($payload.exercises | Where-Object {
            $_.exerciseMotionContract.completionMode -eq "stable_hold"
        }).Count -gt 0
        if (-not $hasRecommendedCandidate -and $hasStaticHold -and [int]$payload.ranking.staticHoldReviewPolicyVersion -lt 1) {
            return $false
        }
        if (-not $hasRecommendedCandidate) {
            # A decoder/network failure is unfinished discovery, including old
            # manifests that mislabeled it as a pose-quality rejection.
            $incompletePoseReviews = @($payload.exercises | ForEach-Object {
                @($_.candidates) + @($_.debugCandidates)
            } | Where-Object {
                $pose = $_.visionPayload.posePrefilter
                $pose.reviewStatus -eq 'incomplete' -or
                -not [string]::IsNullOrWhiteSpace([string]$pose.error) -or
                $pose.failureReason -in @('pose_prefilter_failed', 'youtube_rate_limited')
            })
            if ($incompletePoseReviews.Count -gt 0) { return $false }
        }
        $yieldRequestPath = Join-Path (Split-Path -Parent $WorkItem.exerciseCandidatesPath) 'discovery_yield.request'
        $yieldedTurns = @($payload.exercises | Where-Object {
            $turn = $_.candidateExpansion.discoveryTurn
            $turn.stopReason -in @('scheduler_yield', 'time_budget_exhausted') -or (
                [string]::IsNullOrWhiteSpace([string]$turn.stopReason) -and
                $turn.budgetExhausted -and (Test-Path -LiteralPath $yieldRequestPath) -and
                ([int]$turn.candidateBudget -le 0 -or [int]$turn.reviewedThisTurn -lt [int]$turn.candidateBudget)
            )
        })
        if (-not $hasRecommendedCandidate -and $yieldedTurns.Count -gt 0) { return $false }
        if (-not $hasRecommendedCandidate) {
            $staleCameraRejections = @($payload.exercises | ForEach-Object { $_.debugCandidates } | Where-Object {
                $pose = $_.visionPayload.posePrefilter
                $pose.passed -eq $false -and [int]$pose.cameraPolicyVersion -lt 1 -and
                @($pose.blockingIssues) -contains 'camera_or_track_instability'
            })
            if ($staleCameraRejections.Count -gt 0) { return $false }
        }
        if (-not $hasRecommendedCandidate -and [int]$payload.ranking.sourceRejectionReviewPolicyVersion -lt 1) {
            return $false
        }
        if ("$($signature.exercisePlanSha256)".ToLowerInvariant() -ne $WorkItem.exercisePlanSha256) {
            return $false
        }
        if ("$($signature.equipmentSha256)".ToLowerInvariant() -ne $WorkItem.equipmentSha256) {
            return $false
        }
        $previousSelectionPath = Join-Path $WorkItem.bakeWorkspace "selection_manifest.json"
        $hasPreviousSelection = $false
        if (Test-Path -LiteralPath $previousSelectionPath) {
            $previousSelection = Get-Content -LiteralPath $previousSelectionPath -Raw | ConvertFrom-ReconstructionJson
            $hasPreviousSelection = (
                $null -ne $previousSelection.selected -or
                @($previousSelection.selectedResults).Count -gt 0
            )
        }
        if (
            [int]$signature.policyVersion -ne $discoveryStagePolicyVersion -or
            -not $argumentsMatch
        ) {
            # A previously accepted reconstruction is authoritative evidence
            # that this candidate set contains a usable source. Downstream
            # cleanup, IK, rendering, or validation policy changes must not
            # force another network/VLM discovery pass for that same exercise.
            if (-not $hasPreviousSelection) {
                return $false
            }
        }
        return @($payload.exercises).Count -gt 0
    } catch {
        return $false
    }
}

function Test-MovementSkeletonIntegrity {
    param([string]$Path)

    if ([string]::IsNullOrWhiteSpace($Path) -or -not (Test-Path -LiteralPath $Path)) {
        return $false
    }
    try {
        $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
        return (
            @($payload.jointNames).Count -gt 0 -and
            @($payload.frames).Count -gt 1 -and
            [int]$payload.frameCount -eq @($payload.frames).Count -and
            [double]$payload.fps -gt 0
        )
    } catch {
        return $false
    }
}

function Test-BakeStageReady {
    param([object]$WorkItem)

    $selectionPath = Join-Path $WorkItem.bakeWorkspace "selection_manifest.json"
    if (-not (Test-Path -LiteralPath $selectionPath)) {
        return $false
    }
    try {
        $selection = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-ReconstructionJson
        if ([int]$selection.selectionValidationPolicyVersion -lt $SelectionValidationPolicyVersion) {
            return $false
        }
        $selectedResults = if (
            $selection.PSObject.Properties.Name -contains "selectedResults" -and
            @($selection.selectedResults).Count -gt 0
        ) {
            @($selection.selectedResults)
        } elseif ($null -ne $selection.selected) {
            @($selection.selected)
        } else {
            @()
        }
        if ($selectedResults.Count -eq 0) {
            return $false
        }
        foreach ($selectedResult in $selectedResults) {
            $skeletonPath = "$($selectedResult.selectedWearSkeletonPath)"
            if ([string]::IsNullOrWhiteSpace($skeletonPath)) {
                $skeletonPath = "$($selectedResult.skeletonPath)"
            }
            if (-not (Test-MovementSkeletonIntegrity -Path $skeletonPath)) {
                return $false
            }
        }
        return $true
    } catch {
        return $false
    }
}

function Test-SelectionHasNeedsMotionProcessing {
    param([string]$SelectionPath)

    if ([string]::IsNullOrWhiteSpace($SelectionPath) -or -not (Test-Path -LiteralPath $SelectionPath)) {
        return $false
    }
    try {
        $selection = Get-Content -LiteralPath $SelectionPath -Raw | ConvertFrom-ReconstructionJson
        $results = @()
        if ($selection.PSObject.Properties.Name -contains "candidateResults") {
            $results += @($selection.candidateResults)
        }
        if ($selection.PSObject.Properties.Name -contains "candidateDiagnostics") {
            $results += @($selection.candidateDiagnostics)
        }
        return (@($results | Where-Object { "$($_.status)" -eq "needs_motion_processing" }).Count -gt 0)
    } catch {
        return $false
    }
}

function Test-CandidateIdentityEvidenceComplete {
    param([object]$Candidate)

    if ($null -eq $Candidate -or "$($Candidate.status)" -ne 'recommended') {
        return $false
    }
    $reasons = @($Candidate.scoreReasons | ForEach-Object { "$_" })
    if ($reasons -contains 'vision_review_not_completed') { return $false }

    $vision = $Candidate.visionPayload
    if ($null -eq $vision) { return $true }
    if ($vision -isnot [pscustomobject] -and $vision -isnot [System.Collections.IDictionary]) {
        return $true
    }
    if ($vision.sourceObservedBoundaryAuthoritative) { return $false }

    $identityMatch = $vision.target_identity_match
    if ($null -ne $identityMatch) {
        if ($identityMatch -is [bool]) { return $identityMatch }
        switch ("$identityMatch".Trim().ToLowerInvariant()) {
            { $_ -in @('true', '1', 'yes', 'y') } { return $true }
            { $_ -in @('false', '0', 'no', 'n') } { return $false }
        }
    }

    foreach ($score in @($vision.source_score, $Candidate.visionScore)) {
        if ($null -eq $score) { continue }
        $parsedScore = 0.0
        if ([double]::TryParse(
            "$score",
            [Globalization.NumberStyles]::Float,
            [Globalization.CultureInfo]::InvariantCulture,
            [ref]$parsedScore
        )) {
            return $true
        }
    }
    $fallbackType = "$($vision.deterministicSourceFallback.type)"
    return (
        $fallbackType -eq 'semantic_pose_short_demo' -or
        $reasons -contains 'semantic_pose_short_demo_source_fallback'
    )
}

function Test-HasIdentityReviewedRecommendedCandidate {
    param([string]$CandidatesPath, [object]$Payload)

    if ($null -eq $Payload -and ([string]::IsNullOrWhiteSpace($CandidatesPath) -or
        -not (Test-Path -LiteralPath $CandidatesPath))) {
        return $false
    }
    try {
        if ($null -eq $Payload) {
            $Payload = Get-Content -LiteralPath $CandidatesPath -Raw | ConvertFrom-ReconstructionJson
        }
        foreach ($exercise in @($payload.exercises)) {
            foreach ($candidate in @($exercise.candidates)) {
                if (Test-CandidateIdentityEvidenceComplete -Candidate $candidate) {
                    return $true
                }
            }
        }
    } catch {
        return $false
    }
    return $false
}

function Test-PreparedCandidatesJson {
    param(
        [string]$ExerciseSlug,
        [string]$CandidatesJsonPath,
        [string]$ExpectedVideoId
    )

    try {
        $payload = Get-Content -LiteralPath $CandidatesJsonPath -Raw | ConvertFrom-ReconstructionJson
    } catch {
        throw "Prepared candidates JSON for '$ExerciseSlug' is not valid JSON: $CandidatesJsonPath. $($_.Exception.Message)"
    }
    # Candidate rows may sit at the top level or inside the standard discovery
    # 'exercises' wrapper; either way the manifest must carry exactly one
    # identity-reviewed recommended candidate matching the expected video id.
    $candidateRows = @()
    if ($payload.PSObject.Properties.Name -contains "candidates") {
        $candidateRows = @($payload.candidates)
    } else {
        foreach ($exercise in @($payload.exercises)) {
            if ($null -ne $exercise) {
                $candidateRows += @($exercise.candidates)
            }
        }
    }
    if ($candidateRows.Count -eq 0) {
        throw "Prepared candidates JSON for '$ExerciseSlug' contains no candidates: $CandidatesJsonPath"
    }
    $recommendedRows = @($candidateRows | Where-Object { "$($_.status)" -eq "recommended" })
    if ($recommendedRows.Count -ne 1) {
        throw ("Prepared candidates JSON for '{0}' must contain exactly one recommended candidate and found {1}: {2}" -f $ExerciseSlug, $recommendedRows.Count, $CandidatesJsonPath)
    }
    if ("$($recommendedRows[0].videoId)" -ne $ExpectedVideoId) {
        throw ("Prepared candidates JSON for '{0}' recommends video id '{1}' instead of the expected '{2}': {3}" -f $ExerciseSlug, "$($recommendedRows[0].videoId)", $ExpectedVideoId, $CandidatesJsonPath)
    }
    if (-not (Test-CandidateIdentityEvidenceComplete -Candidate $recommendedRows[0])) {
        throw "Prepared recommended candidate for '$ExerciseSlug' lacks complete identity-review evidence: $CandidatesJsonPath"
    }
}

function Install-PreparedCandidatesJson {
    param(
        [string]$SourcePath,
        [string]$DestinationPath,
        [string]$ExerciseId,
        [string]$ExerciseName,
        [string]$ExerciseSlug
    )

    $payload = Get-Content -LiteralPath $SourcePath -Raw | ConvertFrom-ReconstructionJson
    if ($payload.PSObject.Properties.Name -contains 'exercises') {
        Copy-Item -LiteralPath $SourcePath -Destination $DestinationPath -Force
        return
    }
    if ($payload.PSObject.Properties.Name -notcontains 'candidates') {
        throw "Prepared candidates JSON must contain candidates or exercises: $SourcePath"
    }

    # The prepared manifest validator also accepts a flat candidate envelope.
    # Bake consumes the standard discovery shape, so retain the original fields
    # (including provenance) and add the exercise wrapper it expects.
    $preparedExerciseId = if (-not [string]::IsNullOrWhiteSpace([string]$payload.exerciseId)) {
        [string]$payload.exerciseId
    } else { $ExerciseId }
    $preparedExerciseName = if (-not [string]::IsNullOrWhiteSpace([string]$payload.exerciseName)) {
        [string]$payload.exerciseName
    } else { $ExerciseName }
    $exercise = [ordered]@{
        exerciseId = $preparedExerciseId
        exerciseName = $preparedExerciseName
        slug = $ExerciseSlug
        candidates = @($payload.candidates)
    }
    $payload | Add-Member -NotePropertyName exercises -NotePropertyValue @($exercise) -Force
    $payload | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath $DestinationPath -Encoding utf8
}

function Import-PreparedCandidatesManifest {
    param([string]$ManifestPath)

    if (-not (Test-Path -LiteralPath $ManifestPath -PathType Leaf)) {
        throw "Prepared candidates manifest not found: $ManifestPath"
    }
    try {
        $manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-ReconstructionJson
    } catch {
        throw "Prepared candidates manifest is not valid JSON: $ManifestPath. $($_.Exception.Message)"
    }
    if ([int](Get-ObjectProperty -Object $manifest -Name "schemaVersion") -ne 1) {
        throw "Prepared candidates manifest schemaVersion must be 1: $ManifestPath"
    }
    if ("$(Get-ObjectProperty -Object $manifest -Name 'kind')" -ne "prepared_exercise_candidates") {
        throw "Prepared candidates manifest kind must be 'prepared_exercise_candidates': $ManifestPath"
    }
    $itemsBySlug = @{}
    foreach ($item in @(Get-ObjectProperty -Object $manifest -Name "items")) {
        if ($null -eq $item) {
            throw "Prepared candidates manifest contains a null item: $ManifestPath"
        }
        $exerciseId = "$(Get-ObjectProperty -Object $item -Name 'exerciseId')".Trim()
        $exerciseSlug = "$(Get-ObjectProperty -Object $item -Name 'exerciseSlug')".Trim()
        $candidatesJson = "$(Get-ObjectProperty -Object $item -Name 'candidatesJson')".Trim()
        $expectedVideoId = "$(Get-ObjectProperty -Object $item -Name 'expectedVideoId')".Trim()
        if ([string]::IsNullOrWhiteSpace($exerciseId) -or
            [string]::IsNullOrWhiteSpace($exerciseSlug) -or
            [string]::IsNullOrWhiteSpace($candidatesJson) -or
            [string]::IsNullOrWhiteSpace($expectedVideoId)) {
            throw "Prepared candidates manifest items require non-empty exerciseId, exerciseSlug, candidatesJson, and expectedVideoId: $ManifestPath"
        }
        $retainedSourceInterval = Get-ObjectProperty -Object $item -Name 'retainedSourceInterval'
        if ($null -ne $retainedSourceInterval) {
            foreach ($property in @('schemaVersion', 'workspace', 'videoId', 'exerciseId', 'exerciseName', 'sourceVideoSha256', 'segmentSelectionSha256', 'selectedSegmentSha256', 'exerciseMotionContractSha256')) {
                if ($null -eq (Get-ObjectProperty -Object $retainedSourceInterval -Name $property)) {
                    throw "Prepared retainedSourceInterval for '$exerciseSlug' is missing '$property': $ManifestPath"
                }
            }
            if ([int]$retainedSourceInterval.schemaVersion -ne 1 -or
                [string]$retainedSourceInterval.videoId -cne $expectedVideoId -or
                [string]$retainedSourceInterval.exerciseId -cne $exerciseId) {
                throw "Prepared retainedSourceInterval identity does not match '$exerciseSlug': $ManifestPath"
            }
            foreach ($hashProperty in @('sourceVideoSha256', 'segmentSelectionSha256', 'selectedSegmentSha256', 'exerciseMotionContractSha256')) {
                if ([string]$retainedSourceInterval.$hashProperty -notmatch '^[0-9a-fA-F]{64}$') {
                    throw "Prepared retainedSourceInterval for '$exerciseSlug' has an invalid ${hashProperty}: $ManifestPath"
                }
            }
            if (-not (Test-Path -LiteralPath ([string]$retainedSourceInterval.workspace) -PathType Container)) {
                throw "Prepared retained source workspace for '$exerciseSlug' not found: $($retainedSourceInterval.workspace)"
            }
            $retainedSourceInterval.workspace = Resolve-StrictPath ([string]$retainedSourceInterval.workspace)
            foreach ($hashProperty in @('sourceVideoSha256', 'segmentSelectionSha256', 'selectedSegmentSha256', 'exerciseMotionContractSha256')) {
                $retainedSourceInterval.$hashProperty = ([string]$retainedSourceInterval.$hashProperty).ToLowerInvariant()
            }
        }
        if (-not (Test-Path -LiteralPath $candidatesJson -PathType Leaf)) {
            throw "Prepared candidates JSON not found for '$exerciseSlug': $candidatesJson"
        }
        $slugKey = ConvertTo-Slug $exerciseSlug
        if ($itemsBySlug.ContainsKey($slugKey)) {
            throw "Prepared candidates manifest contains duplicate exerciseSlug '$exerciseSlug': $ManifestPath"
        }
        Test-PreparedCandidatesJson -ExerciseSlug $exerciseSlug -CandidatesJsonPath $candidatesJson -ExpectedVideoId $expectedVideoId
        $itemsBySlug[$slugKey] = [pscustomobject]@{
            exerciseId = $exerciseId
            exerciseSlug = $exerciseSlug
            candidatesJson = (Resolve-StrictPath $candidatesJson)
            expectedVideoId = $expectedVideoId
            retainedSourceInterval = $retainedSourceInterval
        }
    }
    if ($itemsBySlug.Count -eq 0) {
        throw "Prepared candidates manifest contains no items: $ManifestPath"
    }
    return $itemsBySlug
}

function Add-PreparedRetainedSourceInterval {
    param(
        [string]$CandidatesJsonPath,
        [string]$ExpectedVideoId,
        [string]$ExpectedExerciseName,
        [object]$RetainedSourceInterval
    )

    if ($null -eq $RetainedSourceInterval) { return }
    $payload = Get-Content -LiteralPath $CandidatesJsonPath -Raw | ConvertFrom-ReconstructionJson
    $matches = @(
        foreach ($exercise in @($payload.exercises)) {
            foreach ($candidate in @($exercise.candidates)) {
                if ([string]$candidate.videoId -ceq $ExpectedVideoId) { $candidate }
            }
        }
    )
    if ($matches.Count -ne 1) {
        throw "Prepared retained source for video '$ExpectedVideoId' must match exactly one candidate in $CandidatesJsonPath"
    }
    if ([string]$RetainedSourceInterval.exerciseName -ine $ExpectedExerciseName) {
        throw "Prepared retained source exercise name does not match '$ExpectedExerciseName': $CandidatesJsonPath"
    }
    $matches[0] | Add-Member -NotePropertyName retainedSourceInterval -NotePropertyValue $RetainedSourceInterval -Force
    $temporaryPath = "$CandidatesJsonPath.retained-source.tmp"
    $payload | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryPath -Encoding UTF8
    Move-Item -Force -LiteralPath $temporaryPath -Destination $CandidatesJsonPath
}

function Test-MotionProcessingResumeReady {
    param([object]$WorkItem)

    # Incomplete controlled-motion fits already paid RECONSTRUCTION/bake. Resume bake even
    # when DisableStageResume blocks discovery/download stage reuse.
    if ([string]::IsNullOrWhiteSpace($WorkItem.exerciseCandidatesPath) -or
        -not (Test-Path -LiteralPath $WorkItem.exerciseCandidatesPath)) {
        return $false
    }
    if (Test-BakeStageReady -WorkItem $WorkItem) {
        return $false
    }
    # A retained fit is useful only if its discovery manifest can still supply
    # a candidate accepted by bake_and_rank's identity-review gate. Otherwise
    # resuming skips discovery and deterministically fails with
    # no_approved_discovery_candidates.
    if (-not (Test-HasIdentityReviewedRecommendedCandidate -CandidatesPath $WorkItem.exerciseCandidatesPath)) {
        return $false
    }
    $manifestPaths = @(
        (Join-Path $WorkItem.bakeWorkspace "selection_manifest.json"),
        (Join-Path $WorkItem.bakeWorkspace "attempt_manifests/best_no_selection_manifest.json")
    )
    foreach ($manifestPath in $manifestPaths) {
        if (Test-SelectionHasNeedsMotionProcessing -SelectionPath $manifestPath) {
            return $true
        }
    }
    $attemptDir = Join-Path $WorkItem.bakeWorkspace "attempt_manifests"
    if (Test-Path -LiteralPath $attemptDir) {
        foreach ($attemptManifest in @(Get-ChildItem -LiteralPath $attemptDir -Filter "selection_manifest.attempt-*.json" -File -ErrorAction SilentlyContinue)) {
            if (Test-SelectionHasNeedsMotionProcessing -SelectionPath $attemptManifest.FullName) {
                return $true
            }
        }
    }
    return $false
}

function Test-SourceTurnResumePresent {
    param([object]$WorkItem)

    $resumePath = Join-Path $WorkItem.bakeWorkspace "source_turn_resume.json"
    return (Test-Path -LiteralPath $resumePath)
}

function Get-BakeQueuePriority {
    param([object]$WorkItem)

    if (
        ($WorkItem.PSObject.Properties.Name -contains "preparedCandidates" -and $WorkItem.preparedCandidates) -or
        ($WorkItem.PSObject.Properties.Name -contains "motionProcessingResumed" -and $WorkItem.motionProcessingResumed) -or
        (Test-MotionProcessingResumeReady -WorkItem $WorkItem)
    ) {
        return 0
    }
    if (Test-SourceTurnResumePresent -WorkItem $WorkItem) {
        return 1
    }
    return 2
}

function Optimize-PendingBakeQueue {
    param([System.Collections.Queue]$Queue)

    if ($null -eq $Queue -or $Queue.Count -le 1) {
        return
    }
    $items = @($Queue)
    $ranked = [System.Collections.Generic.List[object]]::new()
    for ($order = 0; $order -lt $items.Count; $order += 1) {
        Exit-IfMotionRunInterrupted
        if (-not ($items[$order].PSObject.Properties.Name -contains 'PendingBakePriority')) {
            $items[$order] | Add-Member -NotePropertyName PendingBakePriority -NotePropertyValue (Get-BakeQueuePriority -WorkItem $items[$order])
        }
        $ranked.Add([pscustomobject]@{
            Item = $items[$order]
            SourceWorkTurns = [int]$items[$order].SourceWorkTurns
            Priority = $items[$order].PendingBakePriority
            Order = $order
        })
    }
    $sorted = @($ranked | Sort-Object SourceWorkTurns, Priority, Order)
    Exit-IfMotionRunInterrupted
    $Queue.Clear()
    foreach ($entry in $sorted) {
        [void]$Queue.Enqueue($entry.Item)
    }
}

function Test-SourceDownloadStageReady {
    param(
        [object]$WorkItem,
        [ValidateSet("primary", "fallback")]
        [string]$Kind
    )

    $reportPath = if ($Kind -eq "primary") {
        $WorkItem.sourceDownloadReportPath
    } else {
        $WorkItem.fallbackSourceDownloadReportPath
    }
    $argumentsSha256 = if ($Kind -eq "primary") {
        $WorkItem.primarySourceDownloadArgumentsSha256
    } else {
        $WorkItem.fallbackSourceDownloadArgumentsSha256
    }
    if (-not (Test-Path -LiteralPath $reportPath) -or -not (Test-Path -LiteralPath $WorkItem.exerciseCandidatesPath)) {
        return $false
    }
    try {
        $payload = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-ReconstructionJson
        $signature = $payload.wrapperSourceDownloadSignature
        if ($null -eq $signature -or [int]$signature.schemaVersion -ne 1) {
            return $false
        }
        if ([int]$signature.policyVersion -ne $sourceDownloadStagePolicyVersion -or "$($signature.kind)" -ne $Kind) {
            return $false
        }
        if ("$($signature.argumentsSha256)".ToLowerInvariant() -ne $argumentsSha256) {
            return $false
        }
        if ("$($signature.exercisePlanSha256)".ToLowerInvariant() -ne $WorkItem.exercisePlanSha256) {
            return $false
        }
        if ("$($signature.equipmentSha256)".ToLowerInvariant() -ne $WorkItem.equipmentSha256) {
            return $false
        }
        $candidateSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $WorkItem.exerciseCandidatesPath).Hash.ToLowerInvariant()
        if ("$($signature.candidatesSha256)".ToLowerInvariant() -ne $candidateSha256) {
            return $false
        }
        foreach ($result in @($payload.results)) {
            $artifactPath = "$($result.path)"
            if (-not [string]::IsNullOrWhiteSpace($artifactPath) -and -not (Test-Path -LiteralPath $artifactPath)) {
                return $false
            }
        }
        return $true
    } catch {
        return $false
    }
}

function Start-BakeJob {
    param(
        [object]$WorkItem,
        [bool]$UseExistingCandidatesForFirstAttempt = $true,
        [bool]$ReusePreviousTerminalResults = $false,
        [bool]$YieldAfterUnsuccessfulBake = $true
    )

    if (-not $script:AnnouncedIndividualGeneration) {
        Write-Host "Retrying remaining exercises one at a time."
        $script:AnnouncedIndividualGeneration = $true
    }
    Write-Host ("Generating: {0}" -f $WorkItem.exerciseName)
    $job = Start-Job -InitializationScript $script:ReconstructionJobInitialization -Name $WorkItem.exerciseSlug -ScriptBlock {
        param(
            [string]$PythonCommand,
            [string[]]$DiscoveryArguments,
            [string[]]$BakeArguments,
            [string]$LogPath,
            [string]$CandidatesPath,
            [string]$BakeWorkspace,
            [int]$InitialTargetSuitableCount,
            [int]$MaxTargetSuitableCount,
            [int]$BaseMaxCandidates,
            [int]$BaseVisionCandidates,
            [int]$MaxSelectedResults,
            [bool]$UseExistingCandidatesForFirstAttempt,
            [bool]$ReusePreviousTerminalResults,
            [bool]$YieldAfterUnsuccessfulBake,
            [string]$SnapshotArgumentsSha256,
            [string]$DiscoveryArgumentsSha256,
            [string]$DiscoverySemanticArgumentsSha256,
            [string]$ExercisePlanSha256,
            [string]$EquipmentSha256,
            [int]$DiscoveryStagePolicyVersion
        )

        $ErrorActionPreference = "Continue"

        function Set-ArgumentValue {
            param(
                [string[]]$Arguments,
                [string]$Name,
                [string]$Value
            )
            $result = @()
            $found = $false
            for ($index = 0; $index -lt $Arguments.Count; $index += 1) {
                $argument = $Arguments[$index]
                if ($argument -eq $Name) {
                    $result += @($Name, $Value)
                    $found = $true
                    $index += 1
                    continue
                }
                $result += $argument
            }
            if (-not $found) {
                $result += @($Name, $Value)
            }
            return [string[]]$result
        }

        function Get-RecommendedCandidateCount {
            param([string]$Path)
            if (-not (Test-Path -LiteralPath $Path)) {
                return 0
            }
            try {
                $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
                $recommended = 0
                foreach ($exercise in @($payload.exercises)) {
                    foreach ($item in @($exercise.candidates)) {
                        if ("$($item.status)".ToLowerInvariant() -eq "recommended") {
                            $recommended += 1
                        }
                    }
                }
                return $recommended
            } catch {
                return 0
            }
        }

        function Get-DiscoveryTerminalReason {
            param([string]$Path)
            if (-not (Test-Path -LiteralPath $Path)) {
                return "candidate_evidence_exhausted"
            }
            try {
                $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
                foreach ($exercise in @($payload.exercises)) {
                    $reason = "$($exercise.candidateExpansion.terminalReason)".Trim()
                    if (-not [string]::IsNullOrWhiteSpace($reason)) {
                        return $reason
                    }
                }
            } catch {
            }
            return "candidate_evidence_exhausted"
        }

        function Get-SelectedResultCount {
            param([string]$Workspace)
            $selectionPath = Join-Path $Workspace "selection_manifest.json"
            if (-not (Test-Path -LiteralPath $selectionPath)) {
                return 0
            }
            try {
                $selection = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-ReconstructionJson
                if ($selection -and $selection.PSObject.Properties.Name -contains "selectedResults" -and $selection.selectedResults) {
                    return @($selection.selectedResults).Count
                }
                if ($selection -and $selection.selected) {
                    return 1
                }
                return 0
            } catch {
                return 0
            }
        }

        function Test-SelectionManifest {
            param([string]$Workspace)
            return (Test-Path -LiteralPath (Join-Path $Workspace "selection_manifest.json"))
        }

        function Save-AttemptCandidateSnapshot {
            param(
                [string]$Path,
                [int]$AttemptIndex
            )
            if (-not (Test-Path -LiteralPath $Path)) {
                return $null
            }
            try {
                $snapshotDir = Join-Path (Split-Path -Parent $Path) "attempt_exclusions"
                New-Item -ItemType Directory -Force -Path $snapshotDir | Out-Null
                $snapshotTimestamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
                $snapshotPath = Join-Path $snapshotDir ("youtube_candidates.attempt-{0:D2}.{1}.json" -f $AttemptIndex, $snapshotTimestamp)
                Copy-Item -LiteralPath $Path -Destination $snapshotPath
                return $snapshotPath
            } catch {
                "[$(Get-Date -Format o)] failed to snapshot attempt $AttemptIndex candidates for retry exclusion: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                return $null
            }
        }

        function Get-AttemptCandidateSnapshotPaths {
            param(
                [string]$CandidatesPath,
                [string]$DiscoveryArgumentsSha256,
                [string]$ExercisePlanSha256,
                [string]$EquipmentSha256,
                [int]$DiscoveryStagePolicyVersion
            )
            $snapshotDir = Join-Path (Split-Path -Parent $CandidatesPath) "attempt_exclusions"
            if (-not (Test-Path -LiteralPath $snapshotDir)) {
                return @()
            }
            return @(
                Get-ChildItem -LiteralPath $snapshotDir -Filter "youtube_candidates.attempt-*.json" -File |
                    Sort-Object FullName |
                    ForEach-Object {
                        try {
                            $snapshot = Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-ReconstructionJson
                            $signature = $snapshot.wrapperDiscoverySignature
                            $cachedArgumentsHash = "$($signature.argumentsSha256)".ToLowerInvariant()
                            $expectedArgumentsHash = "$DiscoveryArgumentsSha256".ToLowerInvariant()
                            $cachedPlanHash = "$($signature.exercisePlanSha256)".ToLowerInvariant()
                            $expectedPlanHash = "$ExercisePlanSha256".ToLowerInvariant()
                            $cachedEquipmentHash = "$($signature.equipmentSha256)".ToLowerInvariant()
                            $expectedEquipmentHash = "$EquipmentSha256".ToLowerInvariant()
                            if (
                                $signature -and
                                [int]$signature.schemaVersion -eq 1 -and
                                [int]$signature.policyVersion -eq $DiscoveryStagePolicyVersion -and
                                $cachedArgumentsHash -eq $expectedArgumentsHash -and
                                $cachedPlanHash -eq $expectedPlanHash -and
                                $cachedEquipmentHash -eq $expectedEquipmentHash
                            ) {
                                $_.FullName
                            }
                        } catch {
                            # Unversioned or malformed snapshots must not
                            # permanently exclude candidates under a newer
                            # source-selection policy.
                        }
                    }
            )
        }

        function Get-CandidateEvidenceIdentities {
            param([string]$Path)
            if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
                return @()
            }
            try {
                $payload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
            } catch {
                return @()
            }
            $identities = [System.Collections.Generic.HashSet[string]]::new(
                [System.StringComparer]::OrdinalIgnoreCase
            )
            foreach ($exercise in @($payload.exercises)) {
                foreach ($candidate in @($exercise.candidates)) {
                    if ($null -eq $candidate) {
                        continue
                    }
                    $identity = @(
                        $candidate.videoId,
                        $candidate.id,
                        $candidate.url,
                        $candidate.webpageUrl
                    ) | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } | Select-Object -First 1
                    if ([string]::IsNullOrWhiteSpace([string]$identity)) {
                        $serialized = $candidate | ConvertTo-Json -Depth 64 -Compress
                        $identity = [Convert]::ToHexString(
                            [System.Security.Cryptography.SHA256]::HashData(
                                [System.Text.Encoding]::UTF8.GetBytes($serialized)
                            )
                        )
                    }
                    [void]$identities.Add([string]$identity)
                }
            }
            return @($identities)
        }

        function Get-NewCandidateEvidenceCount {
            param(
                [string]$CandidatesPath,
                [string[]]$PreviousCandidateJsonPaths
            )
            $known = [System.Collections.Generic.HashSet[string]]::new(
                [System.StringComparer]::OrdinalIgnoreCase
            )
            foreach ($previousPath in @($PreviousCandidateJsonPaths | Select-Object -Unique)) {
                foreach ($identity in @(Get-CandidateEvidenceIdentities -Path $previousPath)) {
                    [void]$known.Add([string]$identity)
                }
            }
            $newCount = 0
            foreach ($identity in @(Get-CandidateEvidenceIdentities -Path $CandidatesPath)) {
                if ($known.Add([string]$identity)) {
                    $newCount += 1
                }
            }
            return $newCount
        }

        function Save-AttemptSelectionManifest {
            param(
                [string]$Workspace,
                [int]$AttemptIndex
            )
            $selectionPath = Join-Path $Workspace "selection_manifest.json"
            if (-not (Test-Path -LiteralPath $selectionPath)) {
                return $null
            }
            try {
                $snapshotDir = Join-Path $Workspace "attempt_manifests"
                New-Item -ItemType Directory -Force -Path $snapshotDir | Out-Null
                $snapshotTimestamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
                $snapshotPath = Join-Path $snapshotDir ("selection_manifest.attempt-{0:D2}.{1}.json" -f $AttemptIndex, $snapshotTimestamp)
                Copy-Item -LiteralPath $selectionPath -Destination $snapshotPath
                return $snapshotPath
            } catch {
                "[$(Get-Date -Format o)] failed to snapshot selection manifest for attempt $AttemptIndex`: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                return $null
            }
        }

        function Get-SelectionManifestEvidenceScore {
            param([string]$Path)
            if (-not (Test-Path -LiteralPath $Path)) {
                return -1.0
            }
            try {
                $selection = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
                $score = [double]@($selection.candidateResults).Count
                # Prefer actual interval evidence over a larger set of empty
                # attempts, without outranking review items or a rejected bake.
                if (@($selection.candidateResults.failures | Where-Object {
                    $_.evidence.candidateEvidence
                }).Count -gt 0) {
                    $score += 100.0
                }
                $score += 1000.0 * [double]@($selection.reviewItems).Count
                if ($selection.rejectedBest) {
                    $score += 1000000.0
                    $rejectedBestScore = $selection.rejectedBest.selectionScore
                    if ($null -ne $rejectedBestScore) {
                        $score += [double]$rejectedBestScore
                    }
                }
                return $score
            } catch {
                return -1.0
            }
        }

        function Preserve-BestNoSelectionManifest {
            param([string]$SnapshotPath)
            if ([string]::IsNullOrWhiteSpace($SnapshotPath) -or -not (Test-Path -LiteralPath $SnapshotPath)) {
                return
            }
            $bestPath = Join-Path $BakeWorkspace "attempt_manifests/best_no_selection_manifest.json"
            $snapshotScore = Get-SelectionManifestEvidenceScore -Path $SnapshotPath
            $bestScore = Get-SelectionManifestEvidenceScore -Path $bestPath
            if ($snapshotScore -gt $bestScore) {
                Copy-Item -LiteralPath $SnapshotPath -Destination $bestPath -Force
            }
        }

        function Restore-BestNoSelectionManifest {
            $bestPath = Join-Path $BakeWorkspace "attempt_manifests/best_no_selection_manifest.json"
            if (Test-Path -LiteralPath $bestPath) {
                Copy-Item -LiteralPath $bestPath -Destination (Join-Path $BakeWorkspace "selection_manifest.json") -Force
            }
        }

        function Write-DiscoveryCompletionSignature {
            param([string]$Path)

            if (-not (Test-Path -LiteralPath $Path)) {
                return $false
            }
            try {
                $candidatePayload = Get-Content -LiteralPath $Path -Raw | ConvertFrom-ReconstructionJson
                $candidatePayload | Add-Member -NotePropertyName wrapperDiscoverySignature -NotePropertyValue ([pscustomobject]@{
                    schemaVersion = 1
                    policyVersion = $DiscoveryStagePolicyVersion
                    completedAt = (Get-Date).ToUniversalTime().ToString("o")
                    argumentsSha256 = $DiscoveryArgumentsSha256
                    semanticArgumentsSha256 = $DiscoverySemanticArgumentsSha256
                    exercisePlanSha256 = $ExercisePlanSha256
                    equipmentSha256 = if ([string]::IsNullOrWhiteSpace($EquipmentSha256)) { $null } else { $EquipmentSha256 }
                }) -Force
                $temporaryCandidatesPath = "$Path.tmp"
                $candidatePayload | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryCandidatesPath -Encoding UTF8
                Move-Item -Force -LiteralPath $temporaryCandidatesPath -Destination $Path
                return $true
            } catch {
                "[$(Get-Date -Format o)] discovery completion signature write failed: $($_.Exception.Message)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                return $false
            }
        }

        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogPath) | Out-Null
        if (Test-Path -LiteralPath $LogPath) {
            "[$(Get-Date -Format o)] bake stage started" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        } else {
            "[$(Get-Date -Format o)] movement generation started" | Set-Content -LiteralPath $LogPath -Encoding UTF8
            "[$(Get-Date -Format o)] bake stage started" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        }
        # Begin at the requested initial review target. Starting at the maximum
        # makes a zero-recommendation discovery look as though every retry has
        # already been consumed, so the exercise is never rediscovered.
        $targetSuitableCount = [Math]::Max(1, $InitialTargetSuitableCount)
        $hasTargetLimit = $MaxTargetSuitableCount -gt 0
        $targetLimitLabel = if ($hasTargetLimit) { "$MaxTargetSuitableCount" } else { "evidence-exhaustion" }
        $attemptIndex = 1
        if (-not $SnapshotArgumentsSha256) { $SnapshotArgumentsSha256 = $DiscoveryArgumentsSha256 }
        $previousAttemptCandidateJsonPaths = @(
            Get-AttemptCandidateSnapshotPaths `
                -CandidatesPath $CandidatesPath `
                -DiscoveryArgumentsSha256 $SnapshotArgumentsSha256 `
                -ExercisePlanSha256 $ExercisePlanSha256 `
                -EquipmentSha256 $EquipmentSha256 `
                -DiscoveryStagePolicyVersion $DiscoveryStagePolicyVersion
        )
        $useExistingCandidates = $UseExistingCandidatesForFirstAttempt -and (Test-Path -LiteralPath $CandidatesPath)
        $discoverySecondsTotal = 0.0
        $bakeSecondsTotal = 0.0
        $discoveryAttemptCount = 0
        $bakeAttemptCount = 0
        $maxTransientServerAttempts = 3
        $transientBakeFailureCount = 0
        $attempts = @()
        while ($true) {
            if ($useExistingCandidates) {
                "[$(Get-Date -Format o)] using pre-discovered candidates for attempt $attemptIndex" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                $recommendedCount = Get-RecommendedCandidateCount -Path $CandidatesPath
                if (Test-Path -LiteralPath $CandidatesPath) {
                    $attemptCandidateSnapshotPath = Save-AttemptCandidateSnapshot -Path $CandidatesPath -AttemptIndex $attemptIndex
                    if (-not [string]::IsNullOrWhiteSpace($attemptCandidateSnapshotPath)) {
                        $previousAttemptCandidateJsonPaths += $attemptCandidateSnapshotPath
                    }
                }
                $attempts += [ordered]@{
                    attemptIndex = $attemptIndex
                    stage = "pre_discovered_candidates"
                    exitCode = 0
                    targetSuitableCount = $targetSuitableCount
                    recommendedCount = $recommendedCount
                    elapsedSeconds = 0.0
                }
                $useExistingCandidates = $false
            } else {
                $cumulativeCandidateBudget = if ($hasTargetLimit) {
                    $BaseMaxCandidates * $MaxTargetSuitableCount
                } else {
                    $BaseMaxCandidates
                }
                $attemptMaxCandidates = [Math]::Max($cumulativeCandidateBudget, $targetSuitableCount)
                $attemptVisionCandidates = [Math]::Max($BaseVisionCandidates, $targetSuitableCount)
                $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $DiscoveryArguments -Name "--candidate-review-target-suitable-count" -Value "$targetSuitableCount"
                $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $attemptDiscoveryArgs -Name "--max-candidates" -Value "$attemptMaxCandidates"
                $attemptDiscoveryArgs = Set-ArgumentValue -Arguments $attemptDiscoveryArgs -Name "--vision-candidates-per-exercise" -Value "$attemptVisionCandidates"
                foreach ($previousAttemptCandidateJsonPath in @($previousAttemptCandidateJsonPaths | Select-Object -Unique)) {
                    if (Test-Path -LiteralPath $previousAttemptCandidateJsonPath) {
                        $attemptDiscoveryArgs += @("--exclude-youtube-candidates-json", $previousAttemptCandidateJsonPath)
                    }
                }

                for ($serverAttempt = 1; $serverAttempt -le $maxTransientServerAttempts; $serverAttempt += 1) {
                    "[$(Get-Date -Format o)] discovery attempt $attemptIndex started; target suitable candidates $targetSuitableCount/$targetLimitLabel (server attempt $serverAttempt/$maxTransientServerAttempts)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    $discoveryStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
                    & $PythonCommand @attemptDiscoveryArgs *>> $LogPath
                    $discoveryExitCode = $LASTEXITCODE
                    if ($discoveryExitCode -eq 0 -and -not (Write-DiscoveryCompletionSignature -Path $CandidatesPath)) {
                        $discoveryExitCode = 1
                    }
                    $discoveryStopwatch.Stop()
                    $discoverySeconds = [Math]::Round($discoveryStopwatch.Elapsed.TotalSeconds, 3)
                    $discoverySecondsTotal = [Math]::Round(($discoverySecondsTotal + $discoverySeconds), 3)
                    $discoveryAttemptCount += 1
                    $recommendedCount = Get-RecommendedCandidateCount -Path $CandidatesPath
                    "[$(Get-Date -Format o)] discovery attempt $attemptIndex finished with exit code $discoveryExitCode; recommended $recommendedCount, elapsed ${discoverySeconds}s (server attempt $serverAttempt/$maxTransientServerAttempts)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    $attempts += [ordered]@{
                        attemptIndex = $attemptIndex
                        stage = "discovery"
                        serverAttempt = $serverAttempt
                        exitCode = $discoveryExitCode
                        targetSuitableCount = $targetSuitableCount
                        recommendedCount = $recommendedCount
                        elapsedSeconds = $discoverySeconds
                    }
                    if ($discoveryExitCode -eq 0) {
                        break
                    }
                    $logTail = (Get-Content -LiteralPath $LogPath -Tail 100 -ErrorAction SilentlyContinue) -join "`n"
                    $isTransientServerStartupFailure = $logTail -match "llama-server did not become healthy"
                    if (-not $isTransientServerStartupFailure -or $serverAttempt -ge $maxTransientServerAttempts) {
                        break
                    }
                    "[$(Get-Date -Format o)] retrying discovery after transient llama-server startup failure" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    Start-Sleep -Seconds 5
                }
                if ($discoveryExitCode -ne 0) {
                    [pscustomobject]@{
                        exitCode = $discoveryExitCode
                        stage = "discovery"
                        logPath = $LogPath
                        discoverySeconds = $discoverySecondsTotal
                        bakeSeconds = $bakeSecondsTotal
                        discoveryAttemptCount = $discoveryAttemptCount
                        bakeAttemptCount = $bakeAttemptCount
                        attempts = $attempts
                    }
                    return
                }

                if ($previousAttemptCandidateJsonPaths.Count -gt 0) {
                    $newCandidateEvidenceCount = Get-NewCandidateEvidenceCount `
                        -CandidatesPath $CandidatesPath `
                        -PreviousCandidateJsonPaths $previousAttemptCandidateJsonPaths
                    if ($newCandidateEvidenceCount -eq 0) {
                        "[$(Get-Date -Format o)] discovery returned no new candidate identities; stopping after evidence exhaustion" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                        Restore-BestNoSelectionManifest
                        $restoredSelectionPath = Join-Path $BakeWorkspace "selection_manifest.json"
                        $restoredSelection = if (Test-Path -LiteralPath $restoredSelectionPath) {
                            Get-Content -LiteralPath $restoredSelectionPath -Raw | ConvertFrom-ReconstructionJson
                        } else {
                            $null
                        }
                        $terminalReason = if ($restoredSelection -and $restoredSelection.manualReviewFallback) {
                            $null
                        } else {
                            "no_new_candidate_identities"
                        }
                        [pscustomobject]@{
                            exitCode = 0
                            stage = "discovery_evidence_exhausted"
                            logPath = $LogPath
                            discoverySeconds = $discoverySecondsTotal
                            bakeSeconds = $bakeSecondsTotal
                            discoveryAttemptCount = $discoveryAttemptCount
                            bakeAttemptCount = $bakeAttemptCount
                            noNewWork = $true
                            terminalReason = $terminalReason
                            attempts = $attempts
                        }
                        return
                    }
                }

                if (Test-Path -LiteralPath $CandidatesPath) {
                    $attemptCandidateSnapshotPath = Save-AttemptCandidateSnapshot -Path $CandidatesPath -AttemptIndex $attemptIndex
                    if (-not [string]::IsNullOrWhiteSpace($attemptCandidateSnapshotPath)) {
                        $previousAttemptCandidateJsonPaths += $attemptCandidateSnapshotPath
                    }
                }
            }
            if ($recommendedCount -le 0) {
                if (-not $hasTargetLimit -or $targetSuitableCount -ge $MaxTargetSuitableCount) {
                    Restore-BestNoSelectionManifest
                    [pscustomobject]@{
                        exitCode = 0
                        stage = "discovery_no_recommended"
                        logPath = $LogPath
                        discoverySeconds = $discoverySecondsTotal
                        bakeSeconds = $bakeSecondsTotal
                        discoveryAttemptCount = $discoveryAttemptCount
                        bakeAttemptCount = $bakeAttemptCount
                        noNewWork = $true
                        terminalReason = Get-DiscoveryTerminalReason -Path $CandidatesPath
                        attempts = $attempts
                    }
                    return
                }
                $targetSuitableCount = [Math]::Min($MaxTargetSuitableCount, $targetSuitableCount + 1)
                $attemptIndex += 1
                "[$(Get-Date -Format o)] no recommended candidates; expanding review target to $targetSuitableCount" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                continue
            }

            "[$(Get-Date -Format o)] bake attempt $attemptIndex started with $recommendedCount recommended candidate(s)" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            $bakeStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
            $attemptBakeArguments = @($BakeArguments)
            if ($bakeAttemptCount -gt 0 -or $ReusePreviousTerminalResults) {
                $attemptBakeArguments += "--reuse-previous-terminal-results"
            }
            $previousReconstructionLazyStart = $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START
            $previousGvhmrLazyStart = $env:EXERCISE_MOTION_GVHMR_LAZY_START
            try {
                # The legacy retry runs outside the staged service process. Let
                # its warm-worker client request a supervised restart when a
                # prior GPU handoff stopped the worker. Python publishes that
                # request only after acquiring the shared GPU and Docker locks.
                if ($attemptBakeArguments -contains "--warm-reconstruction-worker") {
                    $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START = "1"
                }
                if ($attemptBakeArguments -contains "--warm-gvhmr-worker") {
                    $env:EXERCISE_MOTION_GVHMR_LAZY_START = "1"
                }
                & $PythonCommand @attemptBakeArguments *>> $LogPath
                $bakeExitCode = $LASTEXITCODE
            }
            finally {
                if ($null -eq $previousReconstructionLazyStart) { Remove-Item Env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START -ErrorAction SilentlyContinue }
                else { $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START = $previousReconstructionLazyStart }
                if ($null -eq $previousGvhmrLazyStart) { Remove-Item Env:EXERCISE_MOTION_GVHMR_LAZY_START -ErrorAction SilentlyContinue }
                else { $env:EXERCISE_MOTION_GVHMR_LAZY_START = $previousGvhmrLazyStart }
            }
            if ($bakeExitCode -eq 75) {
                [pscustomobject]@{ exitCode = 75; stage = "storage"; logPath = $LogPath }
                return
            }
            $bakeStopwatch.Stop()
            $bakeSeconds = [Math]::Round($bakeStopwatch.Elapsed.TotalSeconds, 3)
            $bakeSecondsTotal = [Math]::Round(($bakeSecondsTotal + $bakeSeconds), 3)
            $bakeAttemptCount += 1

            $selectedResultCount = Get-SelectedResultCount -Workspace $BakeWorkspace
            $attemptSelectionSnapshotPath = Save-AttemptSelectionManifest -Workspace $BakeWorkspace -AttemptIndex $attemptIndex
            if ($selectedResultCount -eq 0 -and $attemptSelectionSnapshotPath) {
                $attemptSelection = Get-Content -LiteralPath $attemptSelectionSnapshotPath -Raw | ConvertFrom-ReconstructionJson
                if (@($attemptSelection.candidateResults | Where-Object { $_.status -eq 'needs_motion_processing' }).Count -gt 0) {
                    [pscustomobject]@{
                        exitCode = 0
                        stage = "motion_processing"
                        processingIncomplete = $true
                        logPath = $LogPath
                        selectedResultCount = 0
                        discoverySeconds = $discoverySecondsTotal
                        bakeSeconds = $bakeSecondsTotal
                        discoveryAttemptCount = $discoveryAttemptCount
                        bakeAttemptCount = $bakeAttemptCount
                        attempts = $attempts
                    }
                    return
                }
            }
            if ($selectedResultCount -eq 0) {
                Preserve-BestNoSelectionManifest -SnapshotPath $attemptSelectionSnapshotPath
            }
            "[$(Get-Date -Format o)] bake attempt $attemptIndex finished with exit code $bakeExitCode; selected $selectedResultCount/$MaxSelectedResults result(s), elapsed ${bakeSeconds}s" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            $attempts += [ordered]@{
                attemptIndex = $attemptIndex
                stage = "bake"
                exitCode = $bakeExitCode
                targetSuitableCount = $targetSuitableCount
                recommendedCount = $recommendedCount
                selectedResultCount = $selectedResultCount
                elapsedSeconds = $bakeSeconds
            }
            if ($selectedResultCount -gt 0) {
                if ($selectedResultCount -lt $MaxSelectedResults -and (-not $hasTargetLimit -or $targetSuitableCount -lt $MaxTargetSuitableCount)) {
                    if ($hasTargetLimit) {
                        $targetSuitableCount = [Math]::Min($MaxTargetSuitableCount, $targetSuitableCount + 1)
                    }
                    $attemptIndex += 1
                    "[$(Get-Date -Format o)] selected $selectedResultCount/$MaxSelectedResults result(s); expanding review target to $targetSuitableCount" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    continue
                }
                [pscustomobject]@{
                    exitCode = 0
                    stage = "bake"
                    logPath = $LogPath
                    selectedResultCount = $selectedResultCount
                    discoverySeconds = $discoverySecondsTotal
                    bakeSeconds = $bakeSecondsTotal
                    discoveryAttemptCount = $discoveryAttemptCount
                    bakeAttemptCount = $bakeAttemptCount
                    attempts = $attempts
                }
                return
            }
            if ($bakeExitCode -ne 0 -and -not (Test-SelectionManifest -Workspace $BakeWorkspace)) {
                $logTail = (Get-Content -LiteralPath $LogPath -Tail 100 -ErrorAction SilentlyContinue) -join "`n"
                $isTransientServerStartupFailure = $logTail -match "llama-server did not become healthy"
                if ($isTransientServerStartupFailure -and $transientBakeFailureCount -lt ($maxTransientServerAttempts - 1)) {
                    $transientBakeFailureCount += 1
                    "[$(Get-Date -Format o)] retrying bake after transient llama-server startup failure" | Add-Content -LiteralPath $LogPath -Encoding UTF8
                    Start-Sleep -Seconds 5
                    continue
                }
                [pscustomobject]@{
                    # A transient later attempt must not erase a useful
                    # no-selection diagnosis produced by an earlier bake.
                    exitCode = $bakeExitCode
                    stage = "bake"
                    logPath = $LogPath
                    selectedResultCount = $selectedResultCount
                    discoverySeconds = $discoverySecondsTotal
                    bakeSeconds = $bakeSecondsTotal
                    discoveryAttemptCount = $discoveryAttemptCount
                    bakeAttemptCount = $bakeAttemptCount
                    attempts = $attempts
                }
                Restore-BestNoSelectionManifest
                return
            }
            if ($bakeExitCode -ne 0) {
                "[$(Get-Date -Format o)] bake returned exit code $bakeExitCode after writing a no-selection manifest; expanding review target if possible" | Add-Content -LiteralPath $LogPath -Encoding UTF8
            }

            if ($YieldAfterUnsuccessfulBake) {
                Restore-BestNoSelectionManifest
                [pscustomobject]@{
                    exitCode = 0
                    stage = "bake_round_robin_yield"
                    logPath = $LogPath
                    selectedResultCount = 0
                    discoverySeconds = $discoverySecondsTotal
                    bakeSeconds = $bakeSecondsTotal
                    discoveryAttemptCount = $discoveryAttemptCount
                    bakeAttemptCount = $bakeAttemptCount
                    attempts = $attempts
                    retryPending = $true
                }
                return
            }

            if ($hasTargetLimit -and $targetSuitableCount -ge $MaxTargetSuitableCount) {
                Restore-BestNoSelectionManifest
                [pscustomobject]@{
                    exitCode = 0
                    stage = "bake_no_selection"
                    logPath = $LogPath
                    selectedResultCount = $selectedResultCount
                    discoverySeconds = $discoverySecondsTotal
                    bakeSeconds = $bakeSecondsTotal
                    discoveryAttemptCount = $discoveryAttemptCount
                    bakeAttemptCount = $bakeAttemptCount
                    attempts = $attempts
                }
                return
            }

            if ($hasTargetLimit) {
                $targetSuitableCount = [Math]::Min($MaxTargetSuitableCount, $targetSuitableCount + 1)
            }
            $attemptIndex += 1
            "[$(Get-Date -Format o)] no selected Wear skeleton; expanding review target to $targetSuitableCount" | Add-Content -LiteralPath $LogPath -Encoding UTF8
        }
    } -ArgumentList $PythonCommand, ([string[]]$WorkItem.discoveryArgs), ([string[]]$WorkItem.bakeArgs), $WorkItem.logPath, $WorkItem.exerciseCandidatesPath, $WorkItem.bakeWorkspace, $WorkItem.candidateReviewTargetSuitableCount, $WorkItem.maxCandidateReviewTargetSuitableCount, $WorkItem.maxCandidates, $WorkItem.visionCandidatesPerExercise, $WorkItem.maxSelectedResults, $UseExistingCandidatesForFirstAttempt, $ReusePreviousTerminalResults, $YieldAfterUnsuccessfulBake, (Get-ObjectProperty -Object $WorkItem -Name "snapshotArgumentsSha256"), $WorkItem.discoveryArgumentsSha256, $WorkItem.discoverySemanticArgumentsSha256, $WorkItem.exercisePlanSha256, $WorkItem.equipmentSha256, $discoveryStagePolicyVersion
    $job | Add-Member -MemberType NoteProperty -Name WorkItem -Value $WorkItem
    return $job
}

function ConvertTo-StagedServiceArgument {
    param([AllowEmptyString()][string]$Value)

    $builder = [System.Text.StringBuilder]::new()
    [void]$builder.Append([char]34)
    $backslashCount = 0
    foreach ($character in $Value.ToCharArray()) {
        if ($character -eq [char]92) {
            $backslashCount += 1
            continue
        }
        if ($character -eq [char]34) {
            [void]$builder.Append(([string]([char]92) * (2 * $backslashCount + 1)))
            [void]$builder.Append([char]34)
            $backslashCount = 0
            continue
        }
        if ($backslashCount -gt 0) {
            [void]$builder.Append(([string]([char]92) * $backslashCount))
            $backslashCount = 0
        }
        [void]$builder.Append($character)
    }
    if ($backslashCount -gt 0) {
        [void]$builder.Append(([string]([char]92) * (2 * $backslashCount)))
    }
    [void]$builder.Append([char]34)
    return $builder.ToString()
}

function Get-StagedBakeQueueServiceState {
    param([string]$QueueRoot)

    $statePath = Join-Path $QueueRoot "worker_state.json"
    if (-not (Test-Path -LiteralPath $statePath -PathType Leaf)) {
        return [pscustomobject]@{
            healthy = $false
            processState = "unknown"
            matchingProcess = $false
            state = $null
            process = $null
        }
    }
    try {
        $workerState = Get-Content -LiteralPath $statePath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
        if ([int]$workerState.schemaVersion -ne 1 -or
            -not [string]::Equals([string]$workerState.queueRoot, $QueueRoot, [StringComparison]::OrdinalIgnoreCase)) {
            return [pscustomobject]@{
                healthy = $false
                processState = "unknown"
                matchingProcess = $false
                state = $workerState
                process = $null
            }
        }
        $workerPid = 0
        try { $workerPid = [int]$workerState.pid } catch {}
        if ($workerPid -le 0) {
            return [pscustomobject]@{
                healthy = $false
                processState = "unknown"
                matchingProcess = $false
                state = $workerState
                process = $null
            }
        }
        $workerProcess = Get-Process -Id $workerPid -ErrorAction SilentlyContinue
        if ($null -eq $workerProcess) {
            return [pscustomobject]@{
                healthy = $false
                processState = "stopped"
                matchingProcess = $false
                state = $workerState
                process = $null
            }
        }
        $expectedIdentity = 0L
        try { $expectedIdentity = [int64]$workerState.processIdentity } catch {}
        if ($expectedIdentity -le 0) {
            return [pscustomobject]@{
                healthy = $false
                processState = "unknown"
                matchingProcess = $false
                state = $workerState
                process = $workerProcess
            }
        }
        try {
            $actualIdentity = (Get-MotionProcessIdentity -Process $workerProcess)
            if ($actualIdentity -ne $expectedIdentity -or $workerProcess.HasExited) {
                return [pscustomobject]@{
                    healthy = $false
                    processState = "stopped"
                    matchingProcess = $false
                    state = $workerState
                    process = $workerProcess
                }
            }
        } catch {
            return [pscustomobject]@{
                healthy = $false
                processState = "unknown"
                matchingProcess = $false
                state = $workerState
                process = $workerProcess
            }
        }
        $heartbeatAge = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - [double]$workerState.updatedAtEpoch
        $healthy = (
            [string]$workerState.status -in @("idle", "running") -and
            $heartbeatAge -ge -5 -and $heartbeatAge -lt 20
        )
        return [pscustomobject]@{
            healthy = $healthy
            processState = "running"
            matchingProcess = $true
            state = $workerState
            process = $workerProcess
        }
    } catch {
        return [pscustomobject]@{
            healthy = $false
            processState = "unknown"
            matchingProcess = $false
            state = $null
            process = $null
        }
    }
}

function Get-StagedBakeServiceConfigurationFingerprint {
    param(
        [string]$ConfiguredPythonCommand,
        [int]$MaxWaveItems
    )

    $resolvedPythonCommand = $ConfiguredPythonCommand
    try {
        $command = Get-Command -Name $ConfiguredPythonCommand -ErrorAction Stop | Select-Object -First 1
        if (-not [string]::IsNullOrWhiteSpace([string]$command.Source)) {
            $resolvedPythonCommand = [string]$command.Source
        }
    } catch {
    }
    $serviceEnvironment = [ordered]@{}
    Get-ChildItem Env: | Where-Object { $_.Name -like "EXERCISE_MOTION_*" } | Sort-Object Name | ForEach-Object {
        $serviceEnvironment[[string]$_.Name] = [string]$_.Value
    }
    # The service always enables lazy warm-worker startup, regardless of the
    # caller's ambient values. Fingerprint the effective values it receives.
    $serviceEnvironment["EXERCISE_MOTION_RECONSTRUCTION_LAZY_START"] = "1"
    $serviceEnvironment["EXERCISE_MOTION_GVHMR_LAZY_START"] = "1"
    $payload = [ordered]@{
        pythonCommand = $resolvedPythonCommand
        maxWaveItems = [int]$MaxWaveItems
        environment = $serviceEnvironment
    }
    $json = $payload | ConvertTo-Json -Depth 16 -Compress
    $hasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
        return (($hasher.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join "")
    } finally {
        $hasher.Dispose()
    }
}

function Get-StagedWaveAdmissionMutexNames {
    param(
        [string]$QueueRoot,
        [switch]$IncludeLegacyCompatibility
    )

    $legacyName = "Global\MyWorkoutAssistant.StagedWaveAdmission.v1"
    $statePath = Join-Path $QueueRoot "worker_state.json"
    $lockVersion = 2
    if (Test-Path -LiteralPath $statePath -PathType Leaf) {
        try {
            $state = Get-Content -LiteralPath $statePath -Raw -ErrorAction Stop |
                ConvertFrom-ReconstructionJson -ErrorAction Stop
            if ([int]$state.admissionLockVersion -ne 2) {
                $lockVersion = 1
            }
        } catch {
            # Keep unidentified existing workers on the legacy lock protocol.
            $lockVersion = 1
        }
    }
    if ($lockVersion -eq 1) {
        return @($legacyName)
    }

    $fullQueueRoot = [System.IO.Path]::GetFullPath($QueueRoot)
    $rootPath = [System.IO.Path]::GetPathRoot($fullQueueRoot)
    if ($fullQueueRoot.Length -gt $rootPath.Length) {
        $fullQueueRoot = $fullQueueRoot.TrimEnd(
            [System.IO.Path]::DirectorySeparatorChar,
            [System.IO.Path]::AltDirectorySeparatorChar
        )
    }
    $normalizedQueueRoot = $fullQueueRoot.ToUpperInvariant()
    $hasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes($normalizedQueueRoot)
        $digest = ($hasher.ComputeHash($bytes) | ForEach-Object {
            $_.ToString("x2")
        }) -join ""
    } finally {
        $hasher.Dispose()
    }
    $queueMutexName = "Global\MyWorkoutAssistant.StagedWaveAdmission.v2.$digest"
    if ($IncludeLegacyCompatibility) {
        return @($legacyName, $queueMutexName)
    }
    return @($queueMutexName)
}

function Invoke-WithStagedWaveAdmissionLock {
    param(
        [string]$QueueRoot,
        [scriptblock]$Operation,
        [switch]$IncludeLegacyCompatibility
    )

    $mutexNames = Get-StagedWaveAdmissionMutexNames `
        -QueueRoot $QueueRoot `
        -IncludeLegacyCompatibility:$IncludeLegacyCompatibility
    $mutexes = [System.Collections.Generic.List[object]]::new()
    $owned = [System.Collections.Generic.List[bool]]::new()
    try {
        foreach ($mutexName in $mutexNames) {
            # Named OS mutexes are released automatically if either process exits.
            $mutex = [System.Threading.Mutex]::new($false, [string]$mutexName)
            [void]$mutexes.Add($mutex)
            [void]$owned.Add($false)
            try {
                $ownsMutex = $mutex.WaitOne([TimeSpan]::FromSeconds(30))
            } catch [System.Threading.AbandonedMutexException] {
                $ownsMutex = $true
            }
            if (-not $ownsMutex) {
                throw "Timed out waiting for staged-wave admission lock for '$QueueRoot'."
            }
            $owned[$owned.Count - 1] = $true
        }
        return & $Operation
    } finally {
        for ($index = $mutexes.Count - 1; $index -ge 0; $index--) {
            if ($owned[$index]) {
                $mutexes[$index].ReleaseMutex()
            }
            $mutexes[$index].Dispose()
        }
    }
}

function Start-StagedBakeQueueServiceGeneration {
    param(
        [string]$QueueRoot,
        [string]$PythonCommand,
        [int]$MaxWaveItems,
        [string]$SourceIdentityFingerprint,
        [string]$ConfigurationFingerprint,
        [string]$RepositoryRoot
    )

    $serviceLogPath = Join-Path $QueueRoot "service.log"
    $serviceErrorPath = Join-Path $QueueRoot "service.error.log"
    $serviceArguments = @(
        "-m", "exercise_motion_pkg.staged_wave_service",
        "--queue-root", $QueueRoot,
        "--max-wave-items", [string]$MaxWaveItems,
        "--source-identity-fingerprint", $SourceIdentityFingerprint,
        "--service-configuration-fingerprint", $ConfigurationFingerprint,
        "--idle-timeout-seconds", "600"
    )

    return Invoke-WithStagedWaveAdmissionLock -QueueRoot $QueueRoot -Operation {
        $serviceBeforeLaunch = Get-StagedBakeQueueServiceState -QueueRoot $QueueRoot
        if ($serviceBeforeLaunch.healthy) {
            $sourceIdentityMatches = [string]$serviceBeforeLaunch.state.sourceIdentityFingerprint -eq $SourceIdentityFingerprint
            $configurationMatches = [string]$serviceBeforeLaunch.state.serviceConfigurationFingerprint -eq $ConfigurationFingerprint
            if ($sourceIdentityMatches -and $configurationMatches) {
                return [pscustomobject]@{
                    launched = $false
                    process = $serviceBeforeLaunch.process
                }
            }
            throw "A live staged-wave service changed before replacement; refusing to start a duplicate worker."
        }
        if ($serviceBeforeLaunch.matchingProcess) {
            throw "Staged-wave service process $($serviceBeforeLaunch.state.pid) is still alive before replacement; refusing to start a duplicate worker."
        }

        $pythonExtension = [System.IO.Path]::GetExtension($PythonCommand).ToLowerInvariant()
        $commandArguments = @($serviceArguments | ForEach-Object { ConvertTo-StagedServiceArgument -Value ([string]$_) }) -join " "
        if ($pythonExtension -in @(".cmd", ".bat")) {
            $commandLine = '"{0}" {1}' -f $PythonCommand, $commandArguments
            $startArgument = '/d /s /c "{0}"' -f $commandLine
            $startFilePath = $env:ComSpec
            $startArguments = $startArgument
        } else {
            $startFilePath = $PythonCommand
            $startArguments = $commandArguments
        }

        $previousReconstructionLazyStart = $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START
        $previousGvhmrLazyStart = $env:EXERCISE_MOTION_GVHMR_LAZY_START
        $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START = "1"
        $env:EXERCISE_MOTION_GVHMR_LAZY_START = "1"
        try {
            $stopRequestPath = Join-Path $QueueRoot "stop.request"
            if (Test-Path -LiteralPath $stopRequestPath -PathType Leaf) {
                if ($serviceBeforeLaunch.processState -ne "stopped") {
                    throw "Cannot clear staged-wave stop.request because the previous worker's exit is not confirmed."
                }
                Remove-Item -LiteralPath $stopRequestPath -Force -ErrorAction Stop
            }

            $process = Start-Process `
                -FilePath $startFilePath `
                -ArgumentList $startArguments `
                -WorkingDirectory $RepositoryRoot `
                @hiddenWindow `
                -RedirectStandardOutput $serviceLogPath `
                -RedirectStandardError $serviceErrorPath `
                -PassThru `
                -ErrorAction Stop
        } finally {
            if ($null -eq $previousReconstructionLazyStart) { Remove-Item Env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START -ErrorAction SilentlyContinue }
            else { $env:EXERCISE_MOTION_RECONSTRUCTION_LAZY_START = $previousReconstructionLazyStart }
            if ($null -eq $previousGvhmrLazyStart) { Remove-Item Env:EXERCISE_MOTION_GVHMR_LAZY_START -ErrorAction SilentlyContinue }
            else { $env:EXERCISE_MOTION_GVHMR_LAZY_START = $previousGvhmrLazyStart }
        }

        $startupDeadline = [DateTimeOffset]::UtcNow.AddSeconds(20)
        do {
            Start-Sleep -Milliseconds 200
            $startedService = Get-StagedBakeQueueServiceState -QueueRoot $QueueRoot
            if ($startedService.healthy) {
                return [pscustomobject]@{
                    launched = $true
                    process = $process
                }
            }
            if ($process.HasExited) {
                break
            }
        } while ([DateTimeOffset]::UtcNow -lt $startupDeadline)
        $errorTail = if (Test-Path -LiteralPath $serviceErrorPath) {
            (Get-Content -LiteralPath $serviceErrorPath -Tail 20 -ErrorAction SilentlyContinue) -join [Environment]::NewLine
        } else { "" }
        throw "Staged-wave service failed to publish a valid PID, process-start identity, and heartbeat. Process=$($process.Id). $errorTail"
    }
}

function Ensure-StagedBakeQueueService {
    param([int]$MaxWaveItems)

    $queueRoot = $script:StagedWaveServiceQueueRoot
    $configurationFingerprint = Get-StagedBakeServiceConfigurationFingerprint `
        -ConfiguredPythonCommand $PythonCommand `
        -MaxWaveItems $MaxWaveItems
    foreach ($directoryName in @("requests", "processing", "results", "ambiguous", "cancelled_runs")) {
        New-Item -ItemType Directory -Force -Path (Join-Path $queueRoot $directoryName) | Out-Null
    }
    $existingService = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
    if ($existingService.matchingProcess -and [string]$existingService.state.status -eq "stopping") {
        # Idle shutdown closes admission while holding the same mutex used by
        # producers. Wait for that generation to exit, then start a fresh one.
        [void]$existingService.process.WaitForExit(20000)
        $existingService = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
        if ($existingService.matchingProcess) {
            throw "Staged-wave service process $($existingService.state.pid) is still stopping; refusing to enqueue until its generation exits."
        }
    }
    if ($existingService.healthy) {
        $sourceIdentityMatches = [string]$existingService.state.sourceIdentityFingerprint -eq $script:MotionSourceIdentityFingerprint
        $configurationMatches = [string]$existingService.state.serviceConfigurationFingerprint -eq $configurationFingerprint
        if ($sourceIdentityMatches -and $configurationMatches) {
            return
        }
        $changedIdentity = if (-not $sourceIdentityMatches) { "source identity" } else { "runtime configuration" }
        if ([string]$existingService.state.status -ne "idle") {
            throw "Staged-wave service process $($existingService.state.pid) is still using a different $changedIdentity; refusing to submit work to stale code or settings. Retry after that wave stops."
        }
        $pendingRequests = @(
            Get-ChildItem -LiteralPath (Join-Path $queueRoot "requests") -Filter "*.json" -File -ErrorAction SilentlyContinue
        )
        $processingRequests = @(
            Get-ChildItem -LiteralPath (Join-Path $queueRoot "processing") -Filter "*.json" -File -ErrorAction SilentlyContinue
        )
        if ($pendingRequests.Count -gt 0 -or $processingRequests.Count -gt 0) {
            throw "Staged-wave service $changedIdentity changed while old requests remain queued; refusing to reuse or replace that worker until its queue drains."
        }
        $stopRequestPath = Join-Path $queueRoot "stop.request"
        "$changedIdentity changed" | Set-Content -LiteralPath $stopRequestPath -Encoding UTF8
        [void]$existingService.process.WaitForExit(20000)
        $stoppedService = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
        if ($stoppedService.matchingProcess) {
            throw "Staged-wave service process $($existingService.state.pid) did not stop after its source identity changed; refusing to launch a duplicate worker."
        }
        $existingService = $stoppedService
    }
    if ($existingService.matchingProcess -and [string]$existingService.state.status -ne "stopped") {
        throw "Staged-wave service process $($existingService.state.pid) is alive but its heartbeat is stale or invalid; refusing to launch a second worker."
    }
    if ($existingService.matchingProcess) {
        [void]$existingService.process.WaitForExit(20000)
        $stillRunning = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
        if ($stillRunning.matchingProcess) {
            throw "Staged-wave service process $($existingService.state.pid) is shutting down; refusing to launch a second worker."
        }
    }

    [void](Start-StagedBakeQueueServiceGeneration `
        -QueueRoot $queueRoot `
        -PythonCommand $PythonCommand `
        -MaxWaveItems $MaxWaveItems `
        -SourceIdentityFingerprint $script:MotionSourceIdentityFingerprint `
        -ConfigurationFingerprint $configurationFingerprint `
        -RepositoryRoot $repoRoot)
}

function Publish-StagedBakeQueueRequest {
    param(
        [string]$QueueRoot,
        [int]$MaxWaveItems,
        [string]$RequestTemporaryPath,
        [string]$RequestPath
    )

    while ($true) {
        Ensure-StagedBakeQueueService -MaxWaveItems $MaxWaveItems
        $published = Invoke-WithStagedWaveAdmissionLock `
            -QueueRoot $QueueRoot `
            -IncludeLegacyCompatibility `
            -Operation {
            $service = Get-StagedBakeQueueServiceState -QueueRoot $QueueRoot
            if (
                $service.healthy -and
                [string]$service.state.status -in @("idle", "running")
            ) {
                Move-Item `
                    -LiteralPath $RequestTemporaryPath `
                    -Destination $RequestPath `
                    -Force
                return $true
            }
            if (
                $service.processState -eq "stopped" -or
                ($service.matchingProcess -and [string]$service.state.status -in @("stopping", "stopped"))
            ) {
                return $false
            }
            throw "Cannot confirm a live staged-wave service generation while publishing a request; refusing to leave an unowned queue entry."
        }
        if ($published) {
            return
        }
        # The worker closed admission between Ensure and mutex acquisition.
        # Ensure waits for its exit and launches a fresh generation before the
        # same still-private request file is published on the next iteration.
    }
}

function Stop-StagedBakeQueueServiceProcessTree {
    param(
        [int]$TargetPid,
        [int]$TimeoutMilliseconds = 5000
    )

    try {
        if (Stop-ProcessTreeById -ProcessId $TargetPid -TimeoutMilliseconds $TimeoutMilliseconds) {
            return $true
        }
        Write-Warning "Process-tree termination for staged-wave worker $TargetPid did not complete within $TimeoutMilliseconds ms."
        return $false
    } catch {
        Write-Warning "Process-tree termination for staged-wave worker $TargetPid failed: $($_.Exception.Message)"
        return $false
    }
}

function Stop-StagedBakeQueueService {
    param(
        [switch]$Cancel,
        [switch]$RunFailure,
        [switch]$RunComplete
    )

    if (-not $Cancel -and -not $RunFailure -and -not $RunComplete) {
        # The worker stays available across workout-plan invocations and exits
        # itself after its bounded idle timeout.
        return
    }
    if ($Cancel -and -not (Test-MotionRunCancelRequested)) {
        return $true
    }
    $queueRoot = $script:StagedWaveServiceQueueRoot
    if ([string]::IsNullOrWhiteSpace($queueRoot) -or
        [string]::IsNullOrWhiteSpace($movementRunId) -or
        -not (Test-Path -LiteralPath $queueRoot -PathType Container)) {
        return $true
    }
    if ($Cancel -or $RunFailure) {
        $cancelDirectory = Join-Path $queueRoot "cancelled_runs"
        New-Item -ItemType Directory -Force -Path $cancelDirectory | Out-Null
        $cancelPath = Join-Path $cancelDirectory "$movementRunId.json"
        $cancelPayload = [ordered]@{
            schemaVersion = 1
            runId = $movementRunId
            cancelledAtUtc = (Get-Date).ToUniversalTime().ToString("o")
            reason = if ($RunFailure) { "workout-plan scheduler failed" } else { "motion run cancelled by user" }
        }
        $cancelTemporaryPath = "$cancelPath.$([guid]::NewGuid().ToString('N')).tmp"
        $cancelPayload | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $cancelTemporaryPath -Encoding UTF8
        Move-Item -LiteralPath $cancelTemporaryPath -Destination $cancelPath -Force
    }

    $service = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
    if ($service.processState -eq "stopped") {
        # A valid worker record whose PID is gone or whose start identity no
        # longer matches confirms that this service generation cannot still
        # be using its model dependencies.
        return $true
    }
    if ($service.processState -ne "running" -or -not $service.matchingProcess) {
        # Missing, malformed, or inaccessible state is not proof of shutdown.
        # Keep the model services alive until this worker can be identified.
        Write-Warning "Could not confirm staged-wave worker ownership during shutdown; preserving its model dependencies."
        return $false
    }
    if (@($service.state.activeRequests | Where-Object {
        -not [string]::IsNullOrWhiteSpace([string]$_.runId) -and $_.runId -ne $movementRunId
    }).Count -gt 0) {
        Write-Warning "The staged-wave worker is serving another run; preserving its process and model dependencies."
        return $false
    }
    $activeWavePrefix = "$movementRunId-wave-"
    $activeWaveId = if ($service.state) { [string]$service.state.currentWaveId } else { "" }
    if (-not $activeWaveId.StartsWith($activeWavePrefix, [StringComparison]::OrdinalIgnoreCase) -and
        -not [string]::IsNullOrWhiteSpace($activeWaveId)) {
        # A worker serving another run must remain alive.
        return $true
    }
    if (-not $service.matchingProcess) {
        # The service is already gone. Its claimed request will be recovered
        # as ambiguous on the next start, without replaying model work.
        return $true
    }

    $stopRequestPath = Join-Path $queueRoot "stop.request"
    $stopRequestTemporaryPath = "$stopRequestPath.$([guid]::NewGuid().ToString('N')).tmp"
    $serviceStopRequested = $false
    try {
        $stopReason = if ($RunComplete) {
            "workout-plan run '$movementRunId' completed"
        } else {
            "motion run '$movementRunId' cancelled"
        }
        $stopReason |
            Set-Content -LiteralPath $stopRequestTemporaryPath -Encoding UTF8 -ErrorAction Stop
        Move-Item `
            -LiteralPath $stopRequestTemporaryPath `
            -Destination $stopRequestPath `
            -Force `
            -ErrorAction Stop
        $serviceStopRequested = $true
    } catch {
        Write-Warning "Could not request graceful staged-wave service shutdown: $($_.Exception.Message)"
    } finally {
        if (Test-Path -LiteralPath $stopRequestTemporaryPath -PathType Leaf) {
            Remove-Item -LiteralPath $stopRequestTemporaryPath -Force -ErrorAction SilentlyContinue
        }
    }

    if ($serviceStopRequested) {
        # The service observes stop.request after its active synchronous wave
        # drains. Give that graceful path a short bounded window; a longer wave
        # may require process-tree termination below.
        try {
            [void]$service.process.WaitForExit(3000)
        } catch {
        }
    }
    $fallbackServiceState = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
    if ($fallbackServiceState.processState -eq "stopped") {
        return $true
    }
    if (-not $fallbackServiceState.matchingProcess) {
        Write-Warning "Could not reconfirm staged-wave worker ownership after its graceful-stop window; preserving its model dependencies."
        return $false
    }
    if ([int]$fallbackServiceState.state.pid -ne [int]$service.state.pid -or
        [int64]$fallbackServiceState.state.processIdentity -ne [int64]$service.state.processIdentity) {
        Write-Warning "Staged-wave worker identity changed during its graceful-stop window; preserving its model dependencies."
        return $false
    }

    # The active executor is synchronous and cannot observe cancellation while
    # blocked in model/render work, so it may outlast the graceful window.
    # Terminate its entire Windows process tree only after the owned generation
    # has had that chance to stop itself.
    try {
        [void](Stop-StagedBakeQueueServiceProcessTree `
            -TargetPid ([int]$service.state.pid) `
            -TimeoutMilliseconds 5000)
    } catch {
        Write-Warning "Could not terminate staged-wave worker process tree $($service.state.pid): $($_.Exception.Message)"
    }
    try {
        [void]$fallbackServiceState.process.WaitForExit(1000)
    } catch {
    }
    $terminatedState = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
    if ($terminatedState.processState -eq "stopped") {
        return $true
    }
    Write-Warning "Staged-wave worker shutdown was requested, but process tree $($fallbackServiceState.process.Id) has not confirmed exit."
    return $false
}

function Stop-MotionModelServicesAfterStagedWorker {
    param(
        [bool]$StagedWaveShutdownConfirmed,
        [object]$WarmGvhmrWorker,
        [object]$SharedLlamaServer
    )

    if (-not $StagedWaveShutdownConfirmed) {
        return $false
    }
    Stop-GvhmrWarmWorker -Worker $WarmGvhmrWorker
    Stop-SharedLlamaServer -Server $SharedLlamaServer
    return $true
}

function Get-InterruptedSourceBatchStates {
    param([object[]]$Jobs)

    # The sibling may observe the process exit before the terminating waiter
    # returns its receipt. Join those waiters before consuming either result.
    $finished = @($Jobs | Where-Object { $_.State -eq 'Completed' })
    if (-not $finished) { return }
    try {
        $ready = @(Receive-Job -Job $finished -Keep -ErrorAction Stop)
        if (-not ($ready | Where-Object { $_.serviceStatus -eq $StagedWaveAmbiguousRecoveryStatus })) { return }
        Wait-Job -Job $Jobs -Timeout 8 -ErrorAction Stop | Out-Null
        $stop = $null
        foreach ($job in $Jobs) {
            if ($job.State -ne 'Completed') { return }
            $result = @(Receive-Job -Job $job -Keep -ErrorAction Stop)[-1]
            if ($result.serviceStatus -ne $StagedWaveAmbiguousRecoveryStatus) { return }
            if ($result.stoppedSourceRequest) {
                if ($stop -or $result.stoppedSourceRequest.requestId -cne $job.RequestId -or
                    $result.stoppedSourceRequest.waveId -cne $job.WaveId) { return }
                $stop = $result.stoppedSourceRequest
            }
        }
        if (-not $stop -or @($stop.activeRequests).Count -ne $Jobs.Count) { return }
        $batch = @{}
        foreach ($job in $Jobs) {
            $matching = @($stop.activeRequests | Where-Object {
                $_.requestId -ceq $job.RequestId -and $_.waveId -ceq $job.WaveId -and
                $_.checkpointPath -ceq (Join-Path $job.WaveWorkspace 'staged_wave_checkpoint.json')
            })
            if ($matching.Count -ne 1 -or $batch.ContainsKey($job.RequestId)) { return }
            $states = Get-InterruptedSourceWaveStates -Job $job -StopReceipt $stop
            if (-not $states) { return }
            $batch[$job.RequestId] = $states
        }
        return $batch
    } catch { return }
}

function Get-InterruptedSourceWaveStates {
    param([object]$Job, [object]$StopReceipt)

    if (-not $StopReceipt.candidateKey -or $StopReceipt.deadlineEpoch -le 0) { return }
    try {
        $path = Join-Path $Job.WaveWorkspace 'staged_wave_checkpoint.json'
        $checkpoint = Get-Content -LiteralPath $path -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
        if ($checkpoint.schemaVersion -ne 2 -or $checkpoint.waveId -cne $Job.WaveId -or
            $checkpoint.stage -notin 'source_validation','generation_and_validation' -or
            $checkpoint.items.Count -ne $Job.WorkItems.Count) { return }
        if ($Job.RequestId -ceq $StopReceipt.requestId) {
            $expired = @($checkpoint.items | Where-Object {
                $_.sourceActivity.candidateKey -ceq $StopReceipt.candidateKey -and
                $_.sourceActivity.operationDeadlineEpoch -eq $StopReceipt.deadlineEpoch
            })
            if ($expired.Count -ne 1) { return }
        }
        $states = @{}
        foreach ($work in $Job.WorkItems) {
            $id = [string]$work.exerciseId
            $matchesForItem = @($checkpoint.items | Where-Object {
                $_.exerciseId -ceq $id -and $_.workspace -ceq $work.bakeWorkspace
            })
            if ($matchesForItem.Count -ne 1 -or $states.ContainsKey($id)) { return }
            $item = $matchesForItem[0]
            $states[$id] = @{retryDisposition='operator_inspection'; recoveryError=$StopReceipt.error}
            if ($item.sourceActivity) { continue }
            # Preserve terminal review/processing outcomes without scheduling any work.
            if ($item.status -eq 'retry_required' -and $item.retryDisposition -in 'retry_review','retry_processing','repair_evidence') {
                $states[$id] = $item
                continue
            }
            if ($item.finalValidation.status -ne 'pending' -or
                ($item.finalValidationActivity -and $item.finalValidationActivity.operation -cne 'wait lane')) { continue }
            if ($item.reconstruction.status -eq 'pending' -and $item.status -eq 'retry_required' -and $item.source.deferred -eq $true -and
                $item.source.failureReason -eq 'source_turn_deferred' -and $item.retryDisposition -eq 'continue_source') {
                $states[$id] = $item
                continue
            }
            # Early extraction can finish before the source phase joins. Require
            # its committed output and the same saved cursor. Normal generation
            # rechecks every input and output before reuse, including code identity.
            if ($item.status -ne 'pending' -or $item.source.status -ne 'prepared') { continue }
            $key = $item.source.selectedCandidateKey
            $prepared = @($item.source.attempts | Where-Object { $_.status -eq 'prepared' -and $_.candidateKey -ceq $key })
            if ($prepared.Count -ne 1 -or $prepared[0].workspaceSlug -notmatch '^[a-zA-Z0-9_-]+$' -or
                $key -cne "${id}:$($prepared[0].workspaceSlug)") { continue }
            try {
                $cursor = Get-Content -LiteralPath (Join-Path $work.bakeWorkspace 'source_turn_resume.json') -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                if ($cursor.nextCandidateKey -cne $key) { continue }
                $root = Join-Path $work.bakeWorkspace $prepared[0].workspaceSlug
                $generation = Get-Content -LiteralPath (Join-Path $root 'generation_checkpoint.json') -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                $pkl = $generation.payload.reconstruction_results_pkl
                $output = @($generation.outputs | Where-Object { $_.path -ceq $pkl })
                if ($item.reconstruction.status -eq 'prepared') {
                    $extractions = @($item.reconstruction.attempts | Where-Object {
                        $_.status -eq 'prepared' -and $_.candidateKey -ceq $key -and $_.resultsPath -ceq $pkl
                    })
                    if ($extractions.Count -ne 1 -or $item.finalValidationActivity.operation -cne 'wait lane') { continue }
                } elseif ($item.reconstruction.status -ne 'pending') { continue }
                if (-not [IO.Path]::GetFullPath($pkl).StartsWith((Join-Path $root 'raw/reconstruction/'), [StringComparison]::Ordinal)) {
                    $cacheKey = Split-Path (Split-Path $pkl -Parent) -Leaf
                    if ($cacheKey -cnotmatch '^[a-f0-9]{64}$' -or -not $env:EXERCISE_MOTION_RECONSTRUCTION_CACHE_DIR -or
                        $pkl -cne (Join-Path $env:EXERCISE_MOTION_RECONSTRUCTION_CACHE_DIR "$cacheKey/reconstruction_output.pkl")) { continue }
                }
                if ($output.Count -ne 1 -or
                    (Get-FileHash -LiteralPath $pkl -Algorithm SHA256 -ErrorAction Stop).Hash -ne $output[0].sha256) { continue }
                $states[$id] = @{retryDisposition='continue_source'; source=$item.source}
            } catch { continue }
        }
        return $states
    } catch { return }
}

function Start-StagedBakeWaveJob {
    param(
        [object[]]$WorkItems,
        [int]$WaveIndex
    )

    if ($WorkItems.Count -eq 0) {
        throw "Cannot start an empty staged movement wave."
    }
    $waveId = "{0}-wave-{1:D4}" -f $movementRunId, $WaveIndex
    $waveWorkspace = Join-Path (Join-Path $resolvedWorkspaceRoot "staged-waves") $waveId
    New-Item -ItemType Directory -Force -Path $waveWorkspace | Out-Null
    $waveManifestPath = Join-Path $waveWorkspace "wave_manifest.json"
    $waveLogPath = Join-Path $waveWorkspace "wave.log"
    $staleCheckpointPath = Join-Path $waveWorkspace "staged_wave_checkpoint.json"
    if (Test-Path -LiteralPath $staleCheckpointPath) {
        Remove-Item -LiteralPath $staleCheckpointPath -Force
    }
    $wavePayload = [ordered]@{
        schemaVersion = 1
        runId = $movementRunId
        sourceReviewTurnId = $sourceReviewTurnId
        sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
        waveId = $waveId
        workspace = $waveWorkspace
        items = @(
            $WorkItems | ForEach-Object {
                $candidateSnapshotPath = Join-Path $waveWorkspace ("candidates-{0}.json" -f [guid]::NewGuid().ToString('N'))
                $candidateInput = if ($_.alternateVideoFallback) { $_.alternateVideoFallback } else { $_.exerciseCandidatesPath }
                Copy-Item -LiteralPath $candidateInput -Destination $candidateSnapshotPath -ErrorAction Stop
                if ($_.alternateVideoFallback) { $_.alternateVideoFallback = $null }
                $allowAlternateVideo = (
                    -not $_.preparedCandidates -and -not $_.motionProcessingResumed -and
                    $_.candidateReviewTargetSuitableCount -eq 1 -and
                    ($DiscoveryCandidateBudget -le 0 -or $_.discoveryCandidatesReviewed -lt $DiscoveryCandidateBudget) -and
                    ($DiscoveryTimeBudgetSeconds -le 0 -or $_.discoverySeconds -lt $DiscoveryTimeBudgetSeconds)
                )
                if ($allowAlternateVideo) {
                    $_ | Add-Member -Force -NotePropertyName stagedCandidateSnapshot -NotePropertyValue $candidateSnapshotPath
                }
                [ordered]@{
                    exerciseId = $_.exerciseId
                    exerciseName = $_.exerciseName
                    exercisePlanJson = $_.exercisePlanPath
                    candidatesJson = $candidateSnapshotPath
                    allowAlternateVideoDiscovery = $allowAlternateVideo
                    workspace = $_.bakeWorkspace
                }
            }
        )
    }
    $wavePayload | ConvertTo-Json -Depth 16 | Set-Content -LiteralPath $waveManifestPath -Encoding UTF8
    # Stale markers are cleared once under the session lease. A marker
    # published after that can belong to another active extraction.
    $applicationArguments = @($WorkItems[0].bakeArgs | Select-Object -Skip 2)
    $applicationArguments += @("--staged-wave-manifest", $waveManifestPath)
    $requestId = [guid]::NewGuid().ToString("N")
    $unixEpochTicks = [DateTime]::UnixEpoch.Ticks
    $enqueuedAtUnixNs = [long](([DateTime]::UtcNow.Ticks - $unixEpochTicks) * 100)
    $requestPath = Join-Path (Join-Path $script:StagedWaveServiceQueueRoot "requests") "$requestId.json"
    $requestPayload = [ordered]@{
        schemaVersion = 1
        requestId = $requestId
        enqueuedAtUnixNs = $enqueuedAtUnixNs
        runId = $movementRunId
        waveId = $waveId
        allowCpuPhaseOverlap = $effectiveMaxConcurrentStagedWaves -gt 1
        continuousItem = [bool]$continuousItems
        checkpointPath = Join-Path $waveWorkspace "staged_wave_checkpoint.json"
        sourceIdentityFingerprint = $script:MotionSourceIdentityFingerprint
        serviceConfigurationFingerprint = (Get-StagedBakeServiceConfigurationFingerprint `
            -ConfiguredPythonCommand $PythonCommand `
            -MaxWaveItems $StagedWaveSize)
        arguments = [string[]]$applicationArguments
        logPath = $waveLogPath
    }
    $requestDirectory = Split-Path -Parent $requestPath
    New-Item -ItemType Directory -Force -Path $requestDirectory | Out-Null
    $requestTemporaryPath = "$requestPath.$([guid]::NewGuid().ToString('N')).tmp"
    $requestPayload | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $requestTemporaryPath -Encoding UTF8
    try {
        Publish-StagedBakeQueueRequest `
            -QueueRoot $script:StagedWaveServiceQueueRoot `
            -MaxWaveItems $StagedWaveSize `
            -RequestTemporaryPath $requestTemporaryPath `
            -RequestPath $requestPath
    } finally {
        if (Test-Path -LiteralPath $requestTemporaryPath) {
            Remove-Item -LiteralPath $requestTemporaryPath -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host ("Starting batch {0} ({1} exercises)." -f $WaveIndex, $WorkItems.Count)
    # ThreadJob's throttle is shared by the process. Reserve room for every
    # waiter, the independent output workers, and one coalesced package writer.
    $threadLimit = [Math]::Max(5, [int]$stagedRequestLimit + [int]$stagedDownstreamLimit + [int]$completionWorkerLimit + 1)
    $job = Start-ThreadJob -ThrottleLimit $threadLimit -Name "await-$waveId" -ScriptBlock {
        param(
            [string]$LogPath,
            [string]$WaveWorkspace,
            [string]$ExpectedWaveId,
            [string]$ExpectedRequestId,
            [string]$QueueRoot
        )
        function Get-MotionProcessIdentity {
            param([Parameter(Mandatory = $true)][System.Diagnostics.Process]$Process)
            if ($IsLinux) {
                $statPath = "/proc/$($Process.Id)/stat"
                $stat = [System.IO.File]::ReadAllText($statPath)
                $rparen = $stat.LastIndexOf(")")
                if ($rparen -lt 0) {
                    throw "Malformed proc stat: $statPath"
                }
                $fields = $stat.Substring($rparen + 1).Split([char[]]@(" ", "`t", "`r", "`n"), [System.StringSplitOptions]::RemoveEmptyEntries)
                return [int64]$fields[19]
            }
            return [int64]$Process.StartTime.ToUniversalTime().ToFileTimeUtc()
        }
        $requestPath = Join-Path (Join-Path $QueueRoot "requests") "$ExpectedRequestId.json"
        $processingPath = Join-Path (Join-Path $QueueRoot "processing") "$ExpectedRequestId.json"
        $resultPath = Join-Path (Join-Path $QueueRoot "results") "$ExpectedRequestId.json"
        $statePath = Join-Path $QueueRoot "worker_state.json"
        $stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
        $lastVerifiedWorkerStateSeconds = 0.0
        $reportPath = Join-Path $WaveWorkspace "staged_wave_report.json"
        $report = $null
        $errorMessage = $null
        $exitCode = 1
        $serviceStatus = "failed"
        $stoppedSourceRequest = $null
        $observedExpiredSourceDeadline = $null
        $expiredSourceObservedAtSeconds = $null
        while ($true) {
            if (Test-Path -LiteralPath $resultPath) {
                try {
                    $serviceResult = Get-Content -LiteralPath $resultPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                    if ($serviceResult.requestId -ne $ExpectedRequestId -or $serviceResult.waveId -ne $ExpectedWaveId) {
                        $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                        $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                        $errorMessage = "Staged service published a result with an unexpected request or wave identity. Inspect the retained request and wave workspace before retrying."
                        break
                    }
                    $exitCode = [int]$serviceResult.exitCode
                    $serviceStatus = [string]$serviceResult.status
                    $errorMessage = $serviceResult.error
                    if ($serviceStatus -eq $using:StagedWaveAmbiguousRecoveryStatus) {
                        # The service status is authoritative for recovered
                        # in-flight work; keep it distinct from storage code 75.
                        $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                    } elseif ($exitCode -eq $using:StagedWaveAmbiguousRecoveryExitCode -and
                        [string]::IsNullOrWhiteSpace($serviceStatus)) {
                            $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                    }
                    if ($exitCode -eq 0 -and (Test-Path -LiteralPath $reportPath)) {
                        $report = Get-Content -LiteralPath $reportPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                        if ($report.waveId -ne $ExpectedWaveId) {
                            $report = $null
                            $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                            $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                            $errorMessage = "Staged report has an unexpected wave identity. Inspect the retained wave workspace before retrying."
                        } else {
                            # The supervisor reloads authoritative JSON with the compatibility parser.
                            $report = $null
                        }
                    } elseif ($exitCode -eq 0) {
                        $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                        $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                        $errorMessage = "Staged-wave service reported success without a report file. Inspect the retained wave workspace before retrying."
                    }
                    # The request waiter owns result consumption. Moving the
                    # validated terminal record lets the persistent service
                    # prune old consumed responses without touching results
                    # that a live caller may still need.
                    try {
                        $consumedDirectory = Join-Path $QueueRoot "consumed"
                        New-Item -ItemType Directory -Force -Path $consumedDirectory | Out-Null
                        Move-Item `
                            -LiteralPath $resultPath `
                            -Destination (Join-Path $consumedDirectory "$ExpectedRequestId.json") `
                            -ErrorAction Stop
                    } catch {
                        # Retain the response in results if acknowledgement
                        # cannot be persisted; cleanup must never lose it.
                    }
                    break
                } catch {
                    $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                    $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                    $errorMessage = "Could not validate the staged service response: $($_.Exception.Message). Inspect the retained request and wave workspace before retrying."
                    break
                }
            }
            $workerState = $null
            if (Test-Path -LiteralPath $statePath) {
                try { $workerState = Get-Content -LiteralPath $statePath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop } catch {}
            }
            $requestQueued = Test-Path -LiteralPath $requestPath
            $requestProcessing = Test-Path -LiteralPath $processingPath
            $workerProcess = $null
            $workerIdentityMatches = $false
            if ($workerState) {
                $heartbeatAge = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0 - [double]$workerState.updatedAtEpoch
                $stateQueueMatches = [string]::Equals([string]$workerState.queueRoot, $QueueRoot, [StringComparison]::OrdinalIgnoreCase)
                $workerProcess = Get-Process -Id ([int]$workerState.pid) -ErrorAction SilentlyContinue
                if ($workerProcess -and $null -ne $workerState.processIdentity) {
                    try {
                        $workerIdentityMatches = (Get-MotionProcessIdentity -Process $workerProcess) -eq [int64]$workerState.processIdentity
                    } catch {
                        $workerIdentityMatches = $false
                    }
                }
                $workerMatchesRequest = [string]::Equals(
                    [string]$workerState.currentRequestId,
                    $ExpectedRequestId,
                    [StringComparison]::OrdinalIgnoreCase
                )
                if (-not $workerMatchesRequest) {
                    $workerMatchesRequest = @($workerState.activeRequests | Where-Object { $_.requestId -eq $ExpectedRequestId }).Count -gt 0
                }
                $expiredOperation = $null
                $checkpointPath = Join-Path $WaveWorkspace "staged_wave_checkpoint.json"
                $nowEpoch = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
                if (Test-Path -LiteralPath $checkpointPath -PathType Leaf) {
                    try {
                        $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                        $expiredSource = @()
                        if ([string]::Equals([string]$checkpoint.waveId, $ExpectedWaveId, [StringComparison]::OrdinalIgnoreCase)) {
                            $expiredSource = @($checkpoint.items | Where-Object {
                                $null -ne $_.sourceActivity -and
                                $null -ne $_.sourceActivity.operationDeadlineEpoch -and
                                [double]$_.sourceActivity.operationDeadlineEpoch -gt 0 -and
                                $nowEpoch -ge ([double]$_.sourceActivity.operationDeadlineEpoch + 10.0)
                            } | Select-Object -First 1)
                        }
                        if ($expiredSource.Count -gt 0) {
                            $expiredOperation = [pscustomobject]@{
                                deadlineEpoch = [double]$expiredSource[0].sourceActivity.operationDeadlineEpoch
                                owner = "source_activity_checkpoint"
                                candidateKey = $expiredSource[0].sourceActivity.candidateKey
                                description = [string]$expiredSource[0].sourceActivity.operation
                            }
                        }
                    } catch {}
                }
                if ($null -eq $expiredOperation -and $workerState) {
                    $matchingActive = @($workerState.activeRequests | Where-Object { $_.requestId -eq $ExpectedRequestId } | Select-Object -First 1)
                    if ($matchingActive.Count -gt 0 -and $matchingActive[0].activeDeadlines) {
                        $expiredPhase = @($matchingActive[0].activeDeadlines.PSObject.Properties | ForEach-Object { $_.Value } | Where-Object {
                            $null -ne $_.deadlineEpoch -and [double]$_.deadlineEpoch -gt 0 -and
                            $nowEpoch -ge ([double]$_.deadlineEpoch + 10.0)
                        } | Sort-Object { [double]$_.deadlineEpoch } | Select-Object -First 1)
                        if ($expiredPhase.Count -gt 0) {
                            $expiredOperation = [pscustomobject]@{
                                deadlineEpoch = [double]$expiredPhase[0].deadlineEpoch
                                owner = "accelerator_phase"
                                description = [string]$expiredPhase[0].stage
                            }
                        }
                    }
                }
                if ($null -ne $expiredOperation -and $workerMatchesRequest -and
                    -not (Test-Path -LiteralPath $resultPath)) {
                    $operationDeadline = [double]$expiredOperation.deadlineEpoch
                    $operationOwner = [string]$expiredOperation.owner
                    $observedOperationKey = "$operationOwner|$operationDeadline"
                    if ($null -eq $observedExpiredSourceDeadline -or $observedExpiredSourceDeadline -ne $observedOperationKey) {
                        $observedExpiredSourceDeadline = $observedOperationKey
                        $expiredSourceObservedAtSeconds = $stopwatch.Elapsed.TotalSeconds
                    }
                    # Give the Python service time to persist its all-thread stack
                    # capture after the real source-turn hard cap plus its 10s grace.
                    # The checkpoint remains the hard bound if the heartbeat itself
                    # cannot run (for example, while native code holds the GIL).
                    if (($stopwatch.Elapsed.TotalSeconds - $expiredSourceObservedAtSeconds) -ge 3.0) {
                        $diagnosticPath = $null
                        $matchingActive = @($workerState.activeRequests | Where-Object { $_.requestId -eq $ExpectedRequestId } | Select-Object -First 1)
                        if ($matchingActive.Count -gt 0 -and
                            -not [string]::IsNullOrWhiteSpace([string]$matchingActive[0].stallDiagnosticPath) -and
                            (Test-Path -LiteralPath ([string]$matchingActive[0].stallDiagnosticPath) -PathType Leaf)) {
                            $diagnosticPath = [string]$matchingActive[0].stallDiagnosticPath
                        }
                        # Recheck request result, source budget and exact process
                        # identity immediately before terminating its full tree.
                    $latestState = $null
                    try {
                        $latestState = Get-Content -LiteralPath $statePath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                    } catch {}
                    $latestActive = if ($latestState) {
                        @($latestState.activeRequests | Where-Object {
                            $_.requestId -eq $ExpectedRequestId
                        })
                    } else { @() }
                    $latestProcess = if ($latestState) { Get-Process -Id ([int]$latestState.pid) -ErrorAction SilentlyContinue } else { $null }
                    $latestIdentityMatches = $false
                    if ($latestProcess -and $null -ne $latestState.processIdentity) {
                        try {
                            $latestIdentityMatches = (Get-MotionProcessIdentity -Process $latestProcess) -eq [int64]$latestState.processIdentity
                        } catch {}
                    }
                    $latestBudgetStillExpired = $false
                    try {
                        $latestNowEpoch = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
                        $latestCheckpoint = Get-Content -LiteralPath $checkpointPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                        if ($operationOwner -eq "source_activity_checkpoint" -and
                            [string]::Equals([string]$latestCheckpoint.waveId, $ExpectedWaveId, [StringComparison]::OrdinalIgnoreCase)) {
                            $latestBudgetStillExpired = @($latestCheckpoint.items | Where-Object {
                                $null -ne $_.sourceActivity -and
                                $_.sourceActivity.candidateKey -ceq $expiredOperation.candidateKey -and
                                [double]$_.sourceActivity.operationDeadlineEpoch -eq $operationDeadline -and
                                $latestNowEpoch -ge ([double]$_.sourceActivity.operationDeadlineEpoch + 10.0)
                            }).Count -gt 0
                        }
                    } catch {}
                    if (-not $latestBudgetStillExpired -and $latestState -and $operationOwner -eq "accelerator_phase") {
                        $latestMatchingActive = @($latestState.activeRequests | Where-Object { $_.requestId -eq $ExpectedRequestId } | Select-Object -First 1)
                        if ($latestMatchingActive.Count -gt 0 -and $latestMatchingActive[0].activeDeadlines) {
                            $latestBudgetStillExpired = @($latestMatchingActive[0].activeDeadlines.PSObject.Properties | ForEach-Object { $_.Value } | Where-Object {
                                [double]$_.deadlineEpoch -eq $operationDeadline -and
                                $latestNowEpoch -ge ([double]$_.deadlineEpoch + 10.0)
                            }).Count -gt 0
                        }
                    }
                    # A request timeout must not kill a healthy sibling. The service
                    # fences admission only once every active owner has expired.
                    # Retain hard recovery if native code freezes the entire process.
                    $watchdogCanStop = $latestState.watchdogStopRequests -contains $ExpectedRequestId -or
                        ($latestState.updatedAtEpoch -and ($latestNowEpoch - [double]$latestState.updatedAtEpoch) -gt 20)
                    if ($watchdogCanStop -and $latestActive.Count -gt 0 -and $latestIdentityMatches -and $latestBudgetStillExpired -and
                        [int]$latestState.pid -eq [int]$workerState.pid -and
                        [int64]$latestState.processIdentity -eq [int64]$workerState.processIdentity -and
                        [string]::Equals([string]$latestState.queueRoot, $QueueRoot, [StringComparison]::OrdinalIgnoreCase) -and
                        -not (Test-Path -LiteralPath $resultPath)) {
                        $terminated = $false
                        try {
                            if ($IsWindows) {
                                $terminator = Start-Process `
                                    -FilePath (Join-Path $env:SystemRoot "System32\taskkill.exe") `
                                    -ArgumentList @("/PID", [string]$latestState.pid, "/T", "/F") `
                                    -PassThru `
                                    -WindowStyle Hidden
                                [void]$terminator.WaitForExit(7000)
                                $terminated = $terminator.HasExited -and $terminator.ExitCode -eq 0 -and $latestProcess.WaitForExit(7000)
                            } else {
                                $descendantIds = @(& ps -eo 'pid=,ppid=' | ForEach-Object {
                                    $fields = $_.Trim() -split '\s+'
                                    [pscustomobject]@{ Id = [int]$fields[0]; Parent = [int]$fields[1] }
                                })
                                $treeEnumerated = $LASTEXITCODE -eq 0
                                $toStop = [System.Collections.Generic.List[int]]::new()
                                $queue = [System.Collections.Generic.Queue[int]]::new()
                                $queue.Enqueue([int]$latestState.pid)
                                while ($queue.Count -gt 0) {
                                    $parentId = $queue.Dequeue()
                                    foreach ($child in ($descendantIds | Where-Object { $_.Parent -eq $parentId })) {
                                        $toStop.Add($child.Id)
                                        $queue.Enqueue($child.Id)
                                    }
                                }
                                foreach ($id in ($toStop + [int]$latestState.pid)) { & kill -KILL $id 2>$null }
                                $terminated = $latestProcess.WaitForExit(7000)
                            }
                        } catch {}
                        if ($terminated -and -not (Test-Path -LiteralPath $resultPath)) {
                            # A fitting subprocess may still own an exercise workspace.
                            # Without evidence that the whole tree exited, keep the stop ambiguous.
                            $treeStopped = $IsWindows -or ($treeEnumerated -and
                                ($toStop.Count -eq 0 -or -not (Get-Process -Id $toStop.ToArray() -ErrorAction SilentlyContinue)))
                            if ($treeStopped -and $operationOwner -eq "source_activity_checkpoint") {
                                $stoppedSourceRequest = @{
                                    activeRequests = @($latestState.activeRequests | Select-Object requestId, waveId, checkpointPath)
                                    error = "Shared worker stopped after source timeout for $($expiredOperation.candidateKey)."
                                    requestId = $ExpectedRequestId
                                    waveId = $ExpectedWaveId
                                    candidateKey = $expiredOperation.candidateKey
                                    deadlineEpoch = $operationDeadline
                                }
                            }
                            $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                            $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                            $stackEvidence = if ($diagnosticPath) { "Thread stacks: '$diagnosticPath'." } else { "Thread stack capture was unavailable; the source deadline and owned worker identity were verified." }
                            $errorMessage = "Operation '$($expiredOperation.description)' exceeded its persisted hard deadline ($operationOwner). $stackEvidence The owned service process tree was stopped; its request is retained for ambiguous recovery and wave checkpoints remain available."
                            break
                        }
                    }
                    }
                }
                if ($workerState.schemaVersion -ne 1 -or -not $stateQueueMatches -or
                    $null -eq $workerProcess -or -not $workerIdentityMatches) {
                    # A published request may already have been claimed. If
                    # the owning service cannot be verified before a terminal
                    # result appears, replaying the workspace could collide
                    # with work that completed just before the worker exited.
                    $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                    $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                    $errorMessage = "Staged-wave request has no terminal result and its owning service can no longer be verified. Inspect the retained request, processing record, and wave workspace before retrying."
                    break
                }
                $lastVerifiedWorkerStateSeconds = $stopwatch.Elapsed.TotalSeconds
                if ($heartbeatAge -lt -5 -or $heartbeatAge -gt 20) {
                    # Heartbeat timestamps are liveness hints, not request
                    # completion evidence. A matching live process plus a
                    # queued, claimed, or active request must never enter the
                    # individual retry lane.
                    if (-not $requestQueued -and -not $requestProcessing -and -not $workerMatchesRequest) {
                        $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                        $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                        $errorMessage = "Staged-wave heartbeat is stale and the request is no longer visible in the queue or worker state. Inspect the retained wave workspace before retrying."
                        break
                    }
                } elseif ($workerState.status -eq "stopped" -and
                    -not $requestQueued -and -not $requestProcessing -and -not $workerMatchesRequest) {
                    $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                    $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                    $errorMessage = "Persistent staged-wave service stopped without publishing a terminal result for this request. Inspect the retained wave workspace before retrying."
                    break
                }
            } elseif (($stopwatch.Elapsed.TotalSeconds - $lastVerifiedWorkerStateSeconds) -gt 45) {
                $serviceStatus = $using:StagedWaveAmbiguousRecoveryStatus
                $exitCode = $using:StagedWaveAmbiguousRecoveryExitCode
                $errorMessage = "Persistent staged-wave service state remained unreadable for 45 seconds. Inspect the retained request and wave workspace before retrying."
                break
            }
            Start-Sleep -Milliseconds 250
        }
        $stopwatch.Stop()
        [pscustomobject]@{
            exitCode = $exitCode
            stage = "staged_wave"
            elapsedSeconds = [Math]::Round($stopwatch.Elapsed.TotalSeconds, 3)
            reportPath = $reportPath
            report = $report
            serviceStatus = $serviceStatus
            stoppedSourceRequest = $stoppedSourceRequest
            logPath = $LogPath
            error = $errorMessage
        }
    } -ArgumentList $waveLogPath, $waveWorkspace, $waveId, $requestId, $script:StagedWaveServiceQueueRoot
    $job | Add-Member -MemberType NoteProperty -Name WorkItems -Value $WorkItems
    $job | Add-Member -MemberType NoteProperty -Name IsStagedWave -Value $true
    $job | Add-Member -MemberType NoteProperty -Name WaveWorkspace -Value $waveWorkspace
    $job | Add-Member -MemberType NoteProperty -Name WaveId -Value $waveId
    $job | Add-Member -MemberType NoteProperty -Name RequestId -Value $requestId
    $job | Add-Member -MemberType NoteProperty -Name StartedAt -Value (Get-Date)
    return $job
}

function Start-StagedResultCompletionJob {
    param([object]$WorkItem)

    # Copy only trusted function bodies from this runner. Thread jobs keep the
    # full artifact lineage without serializing nested objects through remoting.
    $definitions = foreach ($name in @(
        'Complete-BakeResult', 'Add-OptionalSeconds', 'Get-OptionalDouble', 'Get-ObjectProperty',
        'Get-SelectionTimingSummary', 'Copy-SelectedFile', 'Assert-SelectedSkeletonReviewParity',
        'Assert-PersistedMovementArtifactState', 'Invoke-PythonModule', 'ConvertTo-CanonicalArtifactStateJson',
        'Get-WearSkeletonIdentity', 'Record-PackagedSkeletonReviewParity', 'New-PackagedArtifactState',
        'Write-AtomicJsonDocument', 'Convert-SelectedSourceVideoToWebm', 'Copy-SelectedPreviewRuntimeAssets',
        'ConvertTo-SelectedPreviewOptionsJson', 'Write-SelectedPreviewHtml', 'ConvertTo-HtmlAttribute',
        'ConvertTo-UrlComponent', 'Copy-SelectedSourceAuditEvidence', 'Copy-SelectedFinalRenderContactSheets',
        'Update-PackagedSelectionArtifactReferences', 'Write-PublishedSelectionAcceptanceMarker',
        'Remove-ExerciseIntermediateArtifacts', 'Remove-IntermediateArtifactFile',
        'Test-MotionRunCancelRequested', 'Write-MotionInterruptReceived'
    )) {
        "function $name {`n$((Get-Item -LiteralPath Function:$name).Definition)`n}"
    }
    $job = Start-ThreadJob -Name "complete-$($WorkItem.exerciseSlug)" -ArgumentList @(
        $WorkItem, $repoRoot, $PythonCommand, $ArtifactRetention, $SelectionValidationPolicyVersion,
        $SourceSelectionPolicyVersion, $RetainedSelectedRevalidationVersion, ($definitions -join "`n")
    ) -ScriptBlock {
        param($item, $repoRoot, $PythonCommand, $ArtifactRetention, $SelectionValidationPolicyVersion,
              $SourceSelectionPolicyVersion, $RetainedSelectedRevalidationVersion, $definitions)
        $ErrorActionPreference = 'Stop'
        . (Join-Path $repoRoot 'scripts/reconstruction_compat.ps1')
        . ([scriptblock]::Create($definitions))
        Complete-BakeResult -WorkItem $item -JobResult ([pscustomobject]@{
            exitCode = 0
            stage = "staged_wave_completion"
            selectedResultCount = 1
            discoverySeconds = 0.0
            bakeSeconds = 0.0
            discoveryAttemptCount = 0
            bakeAttemptCount = 1
            attempts = @()
        })
    }
    $job | Add-Member -MemberType NoteProperty -Name WorkItem -Value $WorkItem
    $job | Add-Member -MemberType NoteProperty -Name IsStagedCompletion -Value $true
    return $job
}

function Stop-ExpiredOutputJob {
    param($Job, [int]$TimeoutSeconds)
    if ($Job.State -ne 'Running' -or -not $Job.PSBeginTime -or
        ((Get-Date) - $Job.PSBeginTime).TotalSeconds -lt $TimeoutSeconds) { return }
    Stop-Job -Job $Job
    $Job | Add-Member -NotePropertyName OutputTimedOut -NotePropertyValue $true
}

function Complete-BakeJob {
    param([object]$Job)

    $workItem = $Job.WorkItem
    $status = "completed"
    $errorMessage = $null
    $failureStage = $null
    $jobResult = $null

    try {
        $received = @(Receive-Job -Job $Job -Wait -ErrorAction Stop)
        if ($received.Count -gt 0) {
            $jobResult = $received[-1]
        }
    } catch {
        $status = "failed"
        $errorMessage = $_.Exception.Message
        $failureStage = "job"
    } finally {
        Remove-Job -Job $Job -Force
    }

    if ($Job.IsStagedCompletion) {
        if ($jobResult -and $jobResult.status -and $jobResult.exerciseId -eq $workItem.exerciseId) {
            return $jobResult
        }
        if ($Job.OutputTimedOut) { $errorMessage = "Output processing timed out. Resume the retained bake." }
        if (-not $errorMessage) { $errorMessage = "Output worker returned no matching exercise summary." }
        return New-TerminalExerciseSummary -WorkItem $workItem -Status "failed" -Stage "selected_output" -ErrorMessage $errorMessage -ExitCode 1
    }
    if ($jobResult -and $jobResult.exitCode -eq 75) {
        Write-Host "Movement generation stopped: insufficient free storage. Free space and resume."
        exit 75
    }
    Complete-BakeResult -WorkItem $workItem -JobResult $jobResult -Status $status -ErrorMessage $errorMessage -FailureStage $failureStage
}

function Complete-BakeResult {
    param([object]$WorkItem, [object]$JobResult, [string]$Status = "completed", [string]$ErrorMessage, [string]$FailureStage)

    if ($jobResult -and $jobResult.retryPending -eq $true) {
        $workItem.discoverySeconds = Add-OptionalSeconds -Current $workItem.discoverySeconds -Value (Get-OptionalDouble -Value $jobResult.discoverySeconds)
        $workItem.discoveryAttemptCount = [int]$workItem.discoveryAttemptCount + [int]$jobResult.discoveryAttemptCount
        $workItem.attempts += @($jobResult.attempts)
        return [ordered]@{
            exerciseId = $workItem.exerciseId
            exerciseName = $workItem.exerciseName
            status = "retry_pending"
            workItem = $workItem
        }
    }

    if ($status -eq "completed" -and (-not $jobResult -or $jobResult.exitCode -ne 0)) {
        $status = "failed"
        $exitCode = if ($jobResult) { $jobResult.exitCode } else { "unknown" }
        $stage = if ($jobResult -and $jobResult.stage) { $jobResult.stage } else { "unknown" }
        $failureStage = $stage
        $detail = Get-ObjectProperty -Object $jobResult -Name "error"
        $detailText = if (-not [string]::IsNullOrWhiteSpace([string]$detail)) { " $detail" } else { "" }
        $failureLogPath = Get-ObjectProperty -Object $jobResult -Name "logPath"
        if ([string]::IsNullOrWhiteSpace([string]$failureLogPath)) { $failureLogPath = $workItem.logPath }
        $errorMessage = "python $stage command failed with exit code $exitCode.$detailText See log: $failureLogPath"
    }

    $selectionPath = Join-Path $workItem.bakeWorkspace "selection_manifest.json"
    $selection = $null
    if (Test-Path -LiteralPath $selectionPath) {
        $selection = Get-Content -LiteralPath $selectionPath -Raw | ConvertFrom-ReconstructionJson
    }
    $selectionTimingSummary = Get-SelectionTimingSummary -Selection $selection
    $selected = if ($selection -and $selection.selected) { $selection.selected } else { $null }
    $manualReviewFallback = if ($selection -and $selection.manualReviewFallback) { $selection.manualReviewFallback } else { $null }
    $selectedOptions = if ($selection -and $selection.PSObject.Properties.Name -contains "selectedResults" -and $selection.selectedResults) {
        @($selection.selectedResults)
    } elseif ($selected) {
        @($selected)
    } else {
        @()
    }
    if ($status -eq "completed" -and $selectedOptions.Count -eq 0) {
        if ($jobResult -and $jobResult.processingIncomplete -eq $true) {
            $status = "needs_motion_processing"
            $errorMessage = "Motion fitting did not finish; resume the retained source and reconstruction."
        } elseif ($jobResult -and -not [string]::IsNullOrWhiteSpace("$($jobResult.terminalReason)")) {
            $status = "no_selection"
            $errorMessage = switch ("$($jobResult.terminalReason)") {
                "discovery_time_budget_exhausted" { "Source review time limit reached; discovery is incomplete. Resume with saved candidate reviews." }
                "discovery_candidate_budget_exhausted" { "Source review candidate limit reached; discovery is incomplete. Resume with saved candidate reviews." }
                "semantic_candidates_exhausted" { "The reviewed source pool contained no semantically compatible candidate." }
                "source_pool_exhausted_after_pose_rejection" { "Semantically compatible candidates were found, but none passed reconstruction pose/visibility checks." }
                "source_pool_exhausted_after_source_review" { "No source interval was approved for reconstruction; see source-review results for rejection or unresolved evidence." }
                "insufficient_reconstruction_ready_sources" { "The reviewed source pool did not contain enough reconstruction-ready movements." }
                default { "No reconstruction-ready source remained after progressive source review." }
            }
        } elseif ($manualReviewFallback) {
            $status = "needs_manual_review"
            $errorMessage = "No candidate passed automatic validation; the best generated movement is available for manual review."
        } else {
            $status = "no_selection"
            $errorMessage = "No Wear skeleton was selected."
        }
    }
    if ($status -eq "completed") {
        $optionIndex = 1
        foreach ($option in $selectedOptions) {
            if ($option.wearSkeletonSettingsBaked -ne $true) {
                $status = "failed"
                $failureStage = "selected_output_validation"
                $errorMessage = "Selected Wear skeleton option $optionIndex does not contain baked preview settings required by Wear."
                break
            }
            $optionIndex += 1
        }
    }

    $candidateCount = $workItem.candidateCount
    $recommendedCandidateCount = 0
    if (Test-Path -LiteralPath $workItem.exerciseCandidatesPath) {
        try {
            $exerciseCandidateManifest = Get-Content -LiteralPath $workItem.exerciseCandidatesPath -Raw | ConvertFrom-ReconstructionJson
            if ($exerciseCandidateManifest.exercises -and $exerciseCandidateManifest.exercises.Count -gt 0) {
                $candidateCount = @($exerciseCandidateManifest.exercises[0].candidates).Count
                foreach ($item in @($exerciseCandidateManifest.exercises[0].candidates)) {
                    if ("$($item.status)".ToLowerInvariant() -eq "recommended") {
                        $recommendedCandidateCount += 1
                    }
                }
            }
        } catch {
            if ($null -eq $candidateCount) {
                $candidateCount = 0
            }
        }
    }
    $retryDiscoverySeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $jobResult -Name "discoverySeconds")
    if ($null -eq $retryDiscoverySeconds) {
        $retryDiscoverySeconds = 0.0
    }
    $bakeCommandSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $jobResult -Name "bakeSeconds")
    if ($null -eq $bakeCommandSeconds) {
        $bakeCommandSeconds = 0.0
    }
    $initialDiscoverySeconds = Get-OptionalDouble -Value $workItem.discoverySeconds
    if ($null -eq $initialDiscoverySeconds) {
        $initialDiscoverySeconds = 0.0
    }
    $attempts = @()
    $attempts += @($workItem.attempts)
    $attempts += @(Get-ObjectProperty -Object $jobResult -Name "attempts")

    $selectedOutputDir = Join-Path $workItem.exerciseWorkspace "selected"
    $selectedWearSkeletonPath = $null
    $selectedPreviewVideoPath = $null
    $selectedInteractivePreviewHtmlPath = $null
    $selectedInputVideoPath = $null
    $selectedInputVideoWebmPath = $null
    $selectedInputVideoSourcePath = $null
    $selectedInputVideoMissing = $false
    $selectedSelectionManifestPath = $null
    $selectedDebugDir = Join-Path $selectedOutputDir "debug"
    $selectedCandidateDebugPath = $null
    $selectedCandidateDecisionsPath = $null
    $selectedResultOutputs = @()
    if ($status -eq "needs_manual_review" -and $manualReviewFallback) {
        $manualReviewOutputDir = Join-Path $workItem.exerciseWorkspace "manual-review"
        $manualReviewFilePrefix = $workItem.exerciseSlug -replace "-", "_"
        $selectedSelectionManifestPath = Copy-SelectedFile `
            -SourcePath $selectionPath `
            -DestinationDirectory $manualReviewOutputDir `
            -DestinationFileName "selection_manifest.json"
        $selectedWearSkeletonPath = Copy-SelectedFile `
            -SourcePath $manualReviewFallback.selectedWearSkeletonPath `
            -DestinationDirectory $manualReviewOutputDir `
            -DestinationFileName "$($manualReviewFilePrefix)_wear_skeleton.json"
        $manualReviewSkeletonParity = Assert-SelectedSkeletonReviewParity `
            -SelectionEntry $manualReviewFallback `
            -SourcePath $manualReviewFallback.selectedWearSkeletonPath `
            -PackagedPath $selectedWearSkeletonPath `
            -ManualReviewFallback
        Record-PackagedSkeletonReviewParity `
            -SelectionManifestPath $selectedSelectionManifestPath `
            -OptionIndex 1 `
            -PackagedPath $selectedWearSkeletonPath `
            -Parity $manualReviewSkeletonParity `
            -ManualReviewFallback
        $selectedPreviewVideoPath = Copy-SelectedFile `
            -SourcePath $manualReviewFallback.selectedReviewVideoPath `
            -DestinationDirectory $manualReviewOutputDir `
            -DestinationFileName "$($manualReviewFilePrefix)_manual_review_preview.webm"
        $selectedInputVideoSourcePath = Get-ObjectProperty -Object $manualReviewFallback -Name "selectedInputVideoPath"
        $selectedInputVideoPath = Copy-SelectedFile `
            -SourcePath $selectedInputVideoSourcePath `
            -DestinationDirectory $manualReviewOutputDir `
            -DestinationFileName "$($manualReviewFilePrefix)_manual_review_input.mp4"
        if ($selectedInputVideoPath) {
            $selectedInputVideoWebmPath = Convert-SelectedSourceVideoToWebm `
                -SourcePath $selectedInputVideoPath `
                -DestinationDirectory $manualReviewOutputDir `
                -DestinationFileName "$($manualReviewFilePrefix)_manual_review_input.webm"
        }
        $manualReviewInteractiveSourcePath = Get-ObjectProperty -Object $manualReviewFallback -Name "sourcePreviewHtmlPath"
        if ([string]::IsNullOrWhiteSpace($manualReviewInteractiveSourcePath)) {
            $manualReviewInteractiveSourcePath = Get-ObjectProperty -Object $manualReviewFallback -Name "previewHtmlPath"
        }
        $selectedInteractivePreviewHtmlPath = Copy-SelectedFile `
            -SourcePath $manualReviewInteractiveSourcePath `
            -DestinationDirectory $manualReviewOutputDir `
            -DestinationFileName "$($manualReviewFilePrefix)_interactive_preview.html"
        Copy-SelectedPreviewRuntimeAssets `
            -SourcePreviewHtmlPath $manualReviewInteractiveSourcePath `
            -DestinationDirectory $manualReviewOutputDir
        $manualReviewStartSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $manualReviewFallback -Name "selectedSectionStartSeconds")
        if ($null -eq $manualReviewStartSeconds) {
            $manualReviewStartSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $manualReviewFallback -Name "sectionStartSeconds")
        }
        if ($null -eq $manualReviewStartSeconds) {
            $manualReviewStartSeconds = 0.0
        }
        $manualReviewEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $manualReviewFallback -Name "selectedSectionEndSeconds")
        if ($null -eq $manualReviewEndSeconds) {
            $manualReviewEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $manualReviewFallback -Name "sectionEndSeconds")
        }
        if ($null -eq $manualReviewEndSeconds) {
            $manualReviewEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $manualReviewFallback -Name "durationSec")
        }
        if ($null -eq $manualReviewEndSeconds) {
            $manualReviewEndSeconds = 0.0
        }
        $manualReviewSettingsJson = ConvertTo-SelectedPreviewOptionsJson `
            -Options (Get-ObjectProperty -Object $manualReviewFallback -Name "settingsOptions") `
            -WearSkeletonPath $selectedWearSkeletonPath
        $selectedPreviewHtmlPath = Join-Path $manualReviewOutputDir "$($manualReviewFilePrefix)_manual_review.html"
        $selectedPreviewHtmlPath = Write-SelectedPreviewHtml `
            -DestinationPath $selectedPreviewHtmlPath `
            -ExerciseName "$($workItem.exerciseName) - Manual review" `
            -OptionIndex 1 `
            -PreviewVideoPath $selectedPreviewVideoPath `
            -InputVideoPath $selectedInputVideoPath `
            -InputVideoWebmPath $selectedInputVideoWebmPath `
            -WearSkeletonPath $selectedWearSkeletonPath `
            -InteractivePreviewPath $selectedInteractivePreviewHtmlPath `
            -StartSeconds $manualReviewStartSeconds `
            -EndSeconds $manualReviewEndSeconds `
            -SettingsOptionsJson $manualReviewSettingsJson
        $selectedResultOutputs = @(
            [ordered]@{
                optionIndex = 1
                label = "Manual review fallback"
                selectionStatus = "needs_manual_review"
                selectedWearSkeletonPath = $selectedWearSkeletonPath
                selectedSkeletonReviewParity = $manualReviewSkeletonParity
                selectedPreviewVideoPath = $selectedPreviewVideoPath
                selectedPreviewHtmlPath = $selectedPreviewHtmlPath
                selectedInteractivePreviewHtmlPath = $selectedInteractivePreviewHtmlPath
                selectedSourceVideoPath = $selectedInputVideoPath
                selectedSourceVideoWebmPath = $selectedInputVideoWebmPath
                selectedSourceVideoOriginalPath = $selectedInputVideoSourcePath
                selectionScore = Get-ObjectProperty -Object $manualReviewFallback -Name "selectionScore"
                candidateTitle = Get-ObjectProperty -Object $manualReviewFallback -Name "candidateTitle"
            }
        )
    }
    if ($status -eq "completed" -and $selectedOptions.Count -gt 0) {
        $selectedFilePrefix = $workItem.exerciseSlug -replace "-", "_"
        $selectedSelectionManifestPath = Copy-SelectedFile `
            -SourcePath $selectionPath `
            -DestinationDirectory $selectedOutputDir `
            -DestinationFileName "selection_manifest.json"
        if (-not $selectedSelectionManifestPath) {
            $status = "failed"
            $failureStage = "selected_output_copy"
            $errorMessage = "Selection manifest was not copied to the selected output directory."
        }
        if ($status -eq "completed") {
            $selectedCandidateDebugPath = Copy-SelectedFile `
                -SourcePath $workItem.exerciseCandidatesPath `
                -DestinationDirectory $selectedDebugDir `
                -DestinationFileName "youtube_candidates.full.json"
            $candidateDecisionsPath = Join-Path (Split-Path -Parent $workItem.exerciseCandidatesPath) "candidate_decisions.jsonl"
            $selectedCandidateDecisionsPath = Copy-SelectedFile `
                -SourcePath $candidateDecisionsPath `
                -DestinationDirectory $selectedDebugDir `
                -DestinationFileName "candidate_decisions.jsonl"
        }
        $optionIndex = 1
        foreach ($option in $selectedOptions) {
            if ($status -ne "completed") {
                break
            }
            $optionSuffix = if ($optionIndex -eq 1) { "" } else { "_option_{0:D2}" -f $optionIndex }
            $optionWearSkeletonPath = Copy-SelectedFile `
                -SourcePath $option.selectedWearSkeletonPath `
                -DestinationDirectory $selectedOutputDir `
                -DestinationFileName "$($selectedFilePrefix)$($optionSuffix)_wear_skeleton.json"
            if (-not $optionWearSkeletonPath) {
                $status = "failed"
                $failureStage = "selected_output_copy"
                $errorMessage = "Selected Wear skeleton option $optionIndex was not copied to the selected output directory."
                break
            }
            try {
                $optionSkeletonReviewParity = Assert-SelectedSkeletonReviewParity `
                    -SelectionEntry $option `
                    -SourcePath $option.selectedWearSkeletonPath `
                    -PackagedPath $optionWearSkeletonPath
                Record-PackagedSkeletonReviewParity `
                    -SelectionManifestPath $selectedSelectionManifestPath `
                    -OptionIndex $optionIndex `
                    -PackagedPath $optionWearSkeletonPath `
                    -Parity $optionSkeletonReviewParity
            } catch {
                $status = "failed"
                $failureStage = "selected_output_parity"
                $errorMessage = $_.Exception.Message
                break
            }
            $optionPreviewVideoPath = $null
            if ($option.selectedReviewVideoPath) {
                $optionPreviewVideoPath = Copy-SelectedFile `
                    -SourcePath $option.selectedReviewVideoPath `
                    -DestinationDirectory $selectedOutputDir `
                    -DestinationFileName "$($selectedFilePrefix)$($optionSuffix)_selected_preview.webm"
            }
            $optionInputVideoSourcePath = if ($option.PSObject.Properties.Name -contains "selectedInputVideoPath") {
                $option.selectedInputVideoPath
            } elseif ($option.PSObject.Properties.Name -contains "copiedInputVideoPath") {
                $option.copiedInputVideoPath
            } else {
                $null
            }
            $optionInputVideoPath = $null
            $optionInputVideoWebmPath = $null
            $optionInputVideoMissing = $false
            if ($optionInputVideoSourcePath) {
                $optionInputVideoPath = Copy-SelectedFile `
                    -SourcePath $optionInputVideoSourcePath `
                    -DestinationDirectory $selectedOutputDir `
                    -DestinationFileName "$($selectedFilePrefix)$($optionSuffix)_selected_input.mp4"
                if (-not $optionInputVideoPath) {
                    $optionInputVideoMissing = $true
                    Write-Warning "Selected input video option $optionIndex was not copied for '$($workItem.exerciseName)': $optionInputVideoSourcePath"
                } else {
                    $optionInputVideoWebmPath = Convert-SelectedSourceVideoToWebm `
                        -SourcePath $optionInputVideoPath `
                        -DestinationDirectory $selectedOutputDir `
                        -DestinationFileName "$($selectedFilePrefix)$($optionSuffix)_selected_input.webm"
                }
            }
            $optionCandidateWorkspace = Get-ObjectProperty -Object $option -Name "candidateWorkspace"
            $optionAuditOutputDirectory = if ($optionIndex -eq 1) {
                $selectedOutputDir
            } else {
                Join-Path $selectedOutputDir ("audit/option_{0:D2}" -f $optionIndex)
            }
            $optionSourceAuditDirectory = Copy-SelectedSourceAuditEvidence `
                -CandidateWorkspace $optionCandidateWorkspace `
                -DestinationDirectory $optionAuditOutputDirectory
            $optionInputSourcePath = Get-ObjectProperty -Object $option -Name "selectedInputSourceVideoPath"
            $optionInputSourceCopyPath = $null
            if (-not [string]::IsNullOrWhiteSpace([string]$optionInputSourcePath)) {
                if (-not (Test-Path -LiteralPath $optionInputSourcePath -PathType Leaf)) {
                    $status = "failed"
                    $failureStage = "selected_output_copy"
                    $errorMessage = "Selected reconstruction input is missing before artifact promotion: $optionInputSourcePath"
                    break
                }
                $sourceInputIsReviewInput = $false
                if (-not [string]::IsNullOrWhiteSpace([string]$optionInputVideoSourcePath) -and
                    -not [string]::IsNullOrWhiteSpace([string]$optionInputVideoPath)) {
                    $sourceInputIsReviewInput = [string]::Equals(
                        [System.IO.Path]::GetFullPath([string]$optionInputSourcePath),
                        [System.IO.Path]::GetFullPath([string]$optionInputVideoSourcePath),
                        [System.StringComparison]::OrdinalIgnoreCase
                    )
                }
                if ($sourceInputIsReviewInput -and $optionInputVideoPath) {
                    $optionInputSourceCopyPath = $optionInputVideoPath
                } else {
                    $sourceInputExtension = [System.IO.Path]::GetExtension([string]$optionInputSourcePath)
                    if ([string]::IsNullOrWhiteSpace($sourceInputExtension)) {
                        $sourceInputExtension = ".mp4"
                    }
                    $optionInputSourceCopyPath = Copy-SelectedFile `
                        -SourcePath ([string]$optionInputSourcePath) `
                        -DestinationDirectory (Join-Path $optionAuditOutputDirectory "processing_evidence") `
                        -DestinationFileName ("selected_input_source{0}{1}" -f $optionSuffix, $sourceInputExtension)
                    if ([string]::IsNullOrWhiteSpace($optionInputSourceCopyPath)) {
                        $status = "failed"
                        $failureStage = "selected_output_copy"
                        $errorMessage = "Selected reconstruction input was not retained for option $optionIndex."
                        break
                    }
                }
            }
            $optionInteractivePreviewSourcePath = Get-ObjectProperty -Object $option -Name "sourcePreviewHtmlPath"
            $optionInteractivePreviewPath = Copy-SelectedFile `
                -SourcePath $optionInteractivePreviewSourcePath `
                -DestinationDirectory $selectedOutputDir `
                -DestinationFileName "$($selectedFilePrefix)$($optionSuffix)_interactive_preview.html"
            Copy-SelectedPreviewRuntimeAssets `
                -SourcePreviewHtmlPath $optionInteractivePreviewSourcePath `
                -DestinationDirectory $selectedOutputDir
            $optionStartSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $option -Name "selectedSectionStartSeconds")
            if ($null -eq $optionStartSeconds) {
                $optionStartSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $option -Name "loopStartSeconds")
            }
            if ($null -eq $optionStartSeconds) {
                $optionStartSeconds = 0.0
            }
            $optionEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $option -Name "selectedSectionEndSeconds")
            if ($null -eq $optionEndSeconds) {
                $optionEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $option -Name "loopEndSeconds")
            }
            if ($null -eq $optionEndSeconds) {
                $optionEndSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $option -Name "durationSec")
            }
            if ($null -eq $optionEndSeconds) {
                $optionEndSeconds = 0.0
            }
            $optionSettingsOptions = Get-ObjectProperty -Object $option -Name "settingsOptions"
            $optionSettingsOptionsJson = ConvertTo-SelectedPreviewOptionsJson `
                -Options $optionSettingsOptions `
                -WearSkeletonPath $optionWearSkeletonPath
            $optionPreviewHtmlPath = Join-Path $selectedOutputDir "$($selectedFilePrefix)$($optionSuffix)_selected_preview.html"
            $optionPreviewHtmlPath = Write-SelectedPreviewHtml `
                -DestinationPath $optionPreviewHtmlPath `
                -ExerciseName $workItem.exerciseName `
                -OptionIndex $optionIndex `
                -PreviewVideoPath $optionPreviewVideoPath `
                -InputVideoPath $optionInputVideoPath `
                -InputVideoWebmPath $optionInputVideoWebmPath `
                -WearSkeletonPath $optionWearSkeletonPath `
                -InteractivePreviewPath $optionInteractivePreviewPath `
                -StartSeconds $optionStartSeconds `
                -EndSeconds $optionEndSeconds `
                -SettingsOptionsJson $optionSettingsOptionsJson
            try {
                $optionContactSheetPaths = Copy-SelectedFinalRenderContactSheets `
                    -SelectionEntry $option `
                    -DestinationDirectory $selectedOutputDir `
                    -OptionIndex $optionIndex
                Update-PackagedSelectionArtifactReferences `
                    -SelectionManifestPath $selectedSelectionManifestPath `
                    -OptionIndex $optionIndex `
                    -SelectedOutputDirectory $selectedOutputDir `
                    -AuditOutputDirectory $optionAuditOutputDirectory `
                    -PackagedSkeletonPath $optionWearSkeletonPath `
                    -ReviewVideoPath $optionPreviewVideoPath `
                    -InputVideoPath $optionInputVideoPath `
                    -InputSourceVideoPath $optionInputSourceCopyPath `
                    -PreviewHtmlPath $optionPreviewHtmlPath `
                    -InteractivePreviewHtmlPath $optionInteractivePreviewPath `
                    -ContactSheetPaths $optionContactSheetPaths
            } catch {
                $status = "failed"
                $failureStage = "selected_output_evidence_copy"
                $errorMessage = $_.Exception.Message
                break
            }
            $selectedResultOutputs += [ordered]@{
                optionIndex = $optionIndex
                label = if ($option.PSObject.Properties.Name -contains "manualSelectionLabel") { $option.manualSelectionLabel } else { "Option $optionIndex" }
                selectedWearSkeletonPath = $optionWearSkeletonPath
                selectedPreviewVideoPath = $optionPreviewVideoPath
                selectedPreviewHtmlPath = $optionPreviewHtmlPath
                selectedInteractivePreviewHtmlPath = $optionInteractivePreviewPath
                selectedSourceVideoPath = $optionInputVideoPath
                selectedSourceVideoWebmPath = $optionInputVideoWebmPath
                selectedSourceVideoOriginalPath = if ($optionInputSourceCopyPath) { $optionInputSourceCopyPath } else { $optionInputVideoPath }
                selectedSourceVideoMissing = $optionInputVideoMissing
                selectedSourceAuditDirectory = $optionSourceAuditDirectory
                selectedSkeletonReviewParity = $optionSkeletonReviewParity
                selectionScore = if ($option.PSObject.Properties.Name -contains "selectionScore") { $option.selectionScore } else { $null }
                candidateTitle = if ($option.PSObject.Properties.Name -contains "candidateTitle") { $option.candidateTitle } else { $null }
            }
            if ($optionIndex -eq 1) {
                $selectedWearSkeletonPath = $optionWearSkeletonPath
                $selectedPreviewVideoPath = $optionPreviewVideoPath
                $selectedInteractivePreviewHtmlPath = $optionInteractivePreviewPath
                $selectedInputVideoPath = $optionInputVideoPath
                $selectedInputVideoWebmPath = $optionInputVideoWebmPath
                $selectedInputVideoSourcePath = if ($optionInputSourceCopyPath) { $optionInputSourceCopyPath } else { $optionInputVideoPath }
                $selectedInputVideoMissing = $optionInputVideoMissing
            }
            $optionIndex += 1
        }
        if ($status -eq "completed") {
            Write-PublishedSelectionAcceptanceMarker `
                -WorkItem $workItem `
                -SelectedOutputDir $selectedOutputDir `
                -SelectionManifestPath $selectedSelectionManifestPath
            Remove-ExerciseIntermediateArtifacts -WorkItem $workItem
        }
    }

    return [ordered]@{
        exerciseId = $workItem.exerciseId
        exerciseName = $workItem.exerciseName
        status = $status
        error = $errorMessage
        stage = if ($status -eq "failed" -and -not [string]::IsNullOrWhiteSpace($failureStage)) { $failureStage } elseif ($status -eq "needs_definition_review") { "exercise_definition" } elseif ($status -eq "no_selection") { "bake_no_selection" } elseif ($status -eq "needs_manual_review") { "manual_review" } else { $null }
        candidateCount = $candidateCount
        recommendedCandidateCount = $recommendedCandidateCount
        excludeCandidateJsonPaths = $workItem.excludeCandidateJsonPaths
        candidatesJsonPath = if ($status -eq "completed") { $null } else { $workItem.exerciseCandidatesPath }
        selectionManifestPath = if ($status -in @("completed", "needs_manual_review") -and $selectedSelectionManifestPath) { $selectedSelectionManifestPath } else { $selectionPath }
        logPath = $workItem.logPath
        selectedWearSkeletonPath = $selectedWearSkeletonPath
        selectedPreviewVideoPath = $selectedPreviewVideoPath
        selectedPreviewHtmlPath = if ($status -eq "needs_manual_review") { $selectedPreviewHtmlPath } else { $null }
        selectedInteractivePreviewHtmlPath = $selectedInteractivePreviewHtmlPath
        selectedSourceVideoPath = $selectedInputVideoPath
        selectedSourceVideoWebmPath = $selectedInputVideoWebmPath
        selectedSourceVideoOriginalPath = $selectedInputVideoSourcePath
        selectedSourceVideoMissing = $selectedInputVideoMissing
        selectedResults = $selectedResultOutputs
        selectedCandidateDebugPath = $selectedCandidateDebugPath
        selectedCandidateDecisionsPath = $selectedCandidateDecisionsPath
        attempts = $attempts
        timings = [ordered]@{
            prefetchSeconds = [Math]::Round([double]$workItem.prefetchSeconds, 3)
            prefetchReused = [bool]$workItem.prefetchReused
            discoverySeconds = [Math]::Round(($initialDiscoverySeconds + $retryDiscoverySeconds), 3)
            discoveryReused = [bool]$workItem.discoveryReused
            initialDiscoverySeconds = [Math]::Round($initialDiscoverySeconds, 3)
            retryDiscoverySeconds = [Math]::Round($retryDiscoverySeconds, 3)
            sourceDownloadSeconds = [Math]::Round([double]$workItem.sourceDownloadSeconds, 3)
            primarySourceDownloadReused = [bool]$workItem.primarySourceDownloadReused
            fallbackSourceDownloadReused = [bool]$workItem.fallbackSourceDownloadReused
            bakeCommandSeconds = [Math]::Round($bakeCommandSeconds, 3)
            bakeReused = [bool]$workItem.bakeReused
            discoveryAttempts = ([int]$workItem.discoveryAttemptCount + [int](Get-ObjectProperty -Object $jobResult -Name "discoveryAttemptCount"))
            bakeAttempts = [int](Get-ObjectProperty -Object $jobResult -Name "bakeAttemptCount")
            selection = $selectionTimingSummary
        }
    }
}

function Write-BakeOutcome {
    param($WorkItem, $Summary)
    $status = $Summary.status
    $errorMessage = $Summary.error
    $selectedResultOutputs = $Summary.selectedResults
    if ($status -eq "completed") {
        $optionText = if ($selectedResultOutputs.Count -gt 1) { " ($($selectedResultOutputs.Count) options)" } else { "" }
        $readyCount = @($summaryByIndex.Values | Where-Object {
            "$($_.status)" -eq 'completed' -and "$($_.exerciseId)" -ne "$($workItem.exerciseId)"
        }).Count + 1
        Write-Host ("SUCCESS: {0} | Validated movement saved{1}. | Library: {2}/{3} ready" -f $workItem.exerciseName, $optionText, $readyCount, $workItems.Count)
    } else {
        $reasonText = if (-not [string]::IsNullOrWhiteSpace($errorMessage)) { " $errorMessage" } else { "" }
        $outcomeLabel = switch ($status) {
            'needs_manual_review' { 'Needs review' }
            'needs_source_review' { 'Needs review' }
            'needs_definition_review' { 'Needs definition review' }
            'no_selection' { 'No suitable movement' }
            default { 'Failed' }
        }
        Write-Host ("{0}: {1}.{2} See {3}" -f $outcomeLabel, $workItem.exerciseName, $reasonText, $workItem.logPath)
    }
}

function Test-UsefulProgressLogLine {
    param([string]$Line)

    if ([string]::IsNullOrWhiteSpace($Line)) {
        return $false
    }
    $usefulPatterns = @(
        "initial discovery attempt",
        "bake stage started",
        "using pre-discovered candidates",
        "discovery attempt",
        "bake attempt",
        "\[bake-and-rank\] candidate .* starting$",
        "\[bake-and-rank\] candidate .* status=",
        "\[bake-and-rank\] candidate .* rejected_",
        "\[bake-and-rank\] candidate .* accepted score=",
        "\[bake-and-rank\] candidate skipped:",
        "\[bake-and-rank\] candidate .* selected",
        "\[bake-and-rank\] source family blocked",
        "\[bake-and-rank\] Stopped after",
        "Checking source videos",
        "Extracting motion",
        "Extracted motion for",
        "Reviewing .* generated movement",
        "Batch finished:",
        "\[youtube\] full download attempt",
        "rejections=\d+/\d+",
        "selected \d+/\d+ result",
        "no recommended candidates",
        "no selected Wear skeleton",
        "finished with exit code",
        "returned exit code",
        "retrying .* after transient",
        "failed",
        "Traceback",
        "Exception",
        "ERROR"
    )
    foreach ($pattern in $usefulPatterns) {
        if ($Line -match $pattern) {
            return $true
        }
    }
    return $false
}

function Get-LatestUsefulLogLine {
    param(
        [string]$Path,
        [switch]$Detailed
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        return $null
    }

    $lines = @(Get-Content -LiteralPath $Path -Tail 80 -ErrorAction SilentlyContinue)
    for ($index = $lines.Count - 1; $index -ge 0; $index -= 1) {
        $line = [string]$lines[$index]
        if (-not [string]::IsNullOrWhiteSpace($line)) {
            $trimmed = $line.Trim()
            if ($Detailed) {
                return $trimmed
            }
            if (Test-UsefulProgressLogLine -Line $trimmed) {
                return $trimmed
            }
        }
    }
    return $null
}

function Write-LiveLogUpdates {
    param([object[]]$RunningJobs)

    foreach ($job in $RunningJobs) {
        $isStagedWave = $job.PSObject.Properties.Name -contains "IsStagedWave" -and $job.IsStagedWave
        if ($isStagedWave) {
            continue
        }
        $path = [string]$job.WorkItem.logPath
        $latestLine = Get-LatestUsefulLogLine -Path $path
        if (-not $latestLine) {
            continue
        }
        if ($script:LiveLogStateByPath.ContainsKey($path) -and $script:LiveLogStateByPath[$path] -eq $latestLine) {
            continue
        }
        $script:LiveLogStateByPath[$path] = $latestLine
        $script:LastProgressDetailByLogPath[$path] = $latestLine
        Write-Host ("  {0}: {1}" -f $job.WorkItem.exerciseName, $latestLine)
    }
}

function Get-RunningJobExerciseNames {
    param([object]$Job)

    if ($Job.PSObject.Properties.Name -contains "WorkItem" -and $null -ne $Job.WorkItem) {
        return @($Job.WorkItem.exerciseName)
    }
    if ($Job.PSObject.Properties.Name -contains "WorkItems" -and $null -ne $Job.WorkItems) {
        return @($Job.WorkItems | ForEach-Object { $_.exerciseName })
    }
    return @()
}

function Format-CompactElapsed {
    param([timespan]$Elapsed)

    if ($Elapsed.TotalSeconds -lt 0) {
        $Elapsed = [timespan]::Zero
    }
    if ($Elapsed.TotalHours -ge 1) {
        return "{0}h {1:D2}m" -f [int][Math]::Floor($Elapsed.TotalHours), $Elapsed.Minutes
    }
    if ($Elapsed.TotalMinutes -ge 1) {
        return "{0}m {1:D2}s" -f [int][Math]::Floor($Elapsed.TotalMinutes), $Elapsed.Seconds
    }
    return "{0}s" -f [int][Math]::Floor($Elapsed.TotalSeconds)
}

function Get-StagedWaveActivityText {
    param([object]$Job, [switch]$IncludeWorkerDetails)

    if (-not ($Job.PSObject.Properties.Name -contains "IsStagedWave") -or -not $Job.IsStagedWave) {
        return $null
    }
    $checkpointPath = Join-Path $Job.WaveWorkspace "staged_wave_checkpoint.json"
    $itemCount = if ($Job.PSObject.Properties.Name -contains "WorkItems") { @($Job.WorkItems).Count } else { 0 }
    if (-not (Test-Path -LiteralPath $checkpointPath)) {
        if ($itemCount -gt 0) {
            return "Starting batch of $itemCount exercises"
        }
        return "Starting batch"
    }
    try {
        $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw | ConvertFrom-ReconstructionJson
        $items = @($checkpoint.items)
        $latestName = [string](Get-ObjectProperty -Object $checkpoint -Name "latestExerciseName")
        $latestSuffix = if (-not [string]::IsNullOrWhiteSpace($latestName)) { " — $latestName" } else { "" }
        switch ("$($checkpoint.stage)") {
            "source_validation" {
                $finished = @($items | Where-Object { "$($_.source.status)" -ne "pending" }).Count
                $usable = @($items | Where-Object { "$($_.source.status)" -eq "prepared" }).Count
                $failed = @($items | Where-Object { "$($_.source.status)" -eq "failed" }).Count
                $workerCount = [int](Get-ObjectProperty -Object $checkpoint.metrics -Name "sourceValidationWorkers")
                $meta = @()
                if ($usable -gt 0) { $meta += "$usable ok" }
                if ($failed -gt 0) { $meta += "$failed fail" }
                if ($workerCount -gt 0) { $meta += "$workerCount lanes" }
                $metaText = if ($meta.Count -gt 0) { " ($($meta -join ', '))" } else { "" }
                $workText = ''
                if ($IncludeWorkerDetails) {
                    $active = @($items | Where-Object {
                        $null -ne (Get-ObjectProperty -Object $_ -Name 'sourceActivity')
                    } | Sort-Object { $_.sourceActivity.startedAt })
                    if ($active.Count -gt 0) {
                        $oldest = $active[0]
                        $age = [DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($oldest.sourceActivity.startedAt)
                        $duration = Format-CompactElapsed -Elapsed $age
                        $video = Get-ObjectProperty -Object $oldest.sourceActivity -Name 'videoId'
                        $op = Get-ObjectProperty -Object $oldest.sourceActivity -Name 'operation'
                        if ([string]::IsNullOrWhiteSpace("$op")) { $op = 'source check' }
                        $op = ("$op" -replace '^preparing and validating source video$', 'prepare/validate' `
                            -replace '^checking source candidates$', 'check candidates')
                        $workText = " | $($active.Count) active: $($oldest.exerciseName)"
                        if ($video) { $workText += " /$video" }
                        $workText += " · $op · $duration"
                    }
                }
                return "Checking sources: $finished/$($items.Count)$metaText$latestSuffix$workText"
            }
            "generation_and_validation" {
                $extracted = @($items | Where-Object { "$($_.reconstruction.status)" -eq 'prepared' }).Count
                $reviewed = @($items | Where-Object { "$($_.finalValidation.status)" -notin @('', 'pending') }).Count
                $kept = @($items | Where-Object { "$($_.status)" -eq 'completed' }).Count
                $active = @($items | Where-Object { $null -ne (Get-ObjectProperty -Object $_ -Name 'finalValidationActivity') }).Count
                return "Processing: $extracted/$($items.Count) extracted | $reviewed reviewed | $kept ready | $active validating"
            }
            "reconstruction_generation" {
                $eligible = @($items | Where-Object { "$($_.source.status)" -eq "prepared" })
                $finished = @($eligible | Where-Object { "$($_.reconstruction.status)" -ne "pending" }).Count
                $failed = @($eligible | Where-Object { "$($_.reconstruction.status)" -eq "failed" }).Count
                $stillRunning = [Math]::Max(0, $eligible.Count - $finished)
                $bits = @("$finished/$($eligible.Count) done")
                if ($failed -gt 0) { $bits += "$failed fail" }
                if ($stillRunning -gt 0) { $bits += "$stillRunning run" }
                return "Extracting: $($bits -join ', ')$latestSuffix"
            }
            "reconstruction_released" {
                $eligible = @($items | Where-Object { "$($_.source.status)" -eq "prepared" })
                $ready = @($eligible | Where-Object { "$($_.reconstruction.status)" -eq "prepared" }).Count
                return "Extraction done ($ready ready) → validate"
            }
            "final_validation" {
                $eligible = @($items | Where-Object { "$($_.reconstruction.status)" -eq "prepared" })
                $finished = @($eligible | Where-Object {
                    $status = "$($_.finalValidation.status)"
                    $status -ne "" -and $status -ne "pending"
                }).Count
                $selected = @($eligible | Where-Object { "$($_.finalValidation.status)" -eq "selected" }).Count
                $manualReview = @($eligible | Where-Object { "$($_.finalValidation.status)" -eq "needs_manual_review" }).Count
                $incomplete = @($eligible | Where-Object { "$($_.finalValidation.status)" -eq "incomplete_processing" }).Count
                $failed = @($eligible | Where-Object { "$($_.finalValidation.status)" -in @("failed", "no_selection") }).Count
                $pending = @($eligible | Where-Object {
                    $status = "$($_.finalValidation.status)"
                    $status -eq "" -or $status -eq "pending"
                })
                $workerCount = [int](Get-ObjectProperty -Object $checkpoint.metrics -Name "finalValidationWorkers")
                $budget = Get-ObjectProperty -Object $checkpoint.metrics -Name "resourceBudget"
                $fitSlots = [int](Get-ObjectProperty -Object $budget -Name "cpuFitSlots")
                if ($fitSlots -le 0) {
                    $fitSlots = [int](Get-ObjectProperty -Object $checkpoint.metrics -Name "finalValidationFitSlots")
                }
                $meta = @()
                if ($selected -gt 0) { $meta += "$selected keep" }
                if ($manualReview -gt 0) { $meta += "$manualReview manual review" }
                if ($incomplete -gt 0) { $meta += "$incomplete incomplete" }
                if ($failed -gt 0) { $meta += "$failed fail" }
                if ($workerCount -gt 0 -and $fitSlots -gt 0) { $meta += "$workerCount lanes/$fitSlots fit" }
                elseif ($workerCount -gt 0) { $meta += "$workerCount lanes" }
                elseif ($fitSlots -gt 0) { $meta += "$fitSlots fit" }
                $metaText = if ($meta.Count -gt 0) { " ($($meta -join ', '))" } else { "" }
                $workText = ''
                if ($IncludeWorkerDetails -and $pending.Count -gt 0) {
                    $running = @($pending | Where-Object {
                        $activity = Get-ObjectProperty -Object $_ -Name 'finalValidationActivity'
                        if ($null -eq $activity) { return $false }
                        $operation = "$(Get-ObjectProperty -Object $activity -Name 'operation')"
                        $operation -ne '' -and $operation -ne 'wait lane'
                    } | Sort-Object {
                        $updated = Get-ObjectProperty -Object $_.finalValidationActivity -Name 'updatedAt'
                        if ([string]::IsNullOrWhiteSpace("$updated")) {
                            "$($_.finalValidationActivity.startedAt)"
                        } else {
                            "$updated"
                        }
                    })
                    $queued = [Math]::Max(0, $pending.Count - $running.Count)
                    if ($running.Count -gt 0) {
                        $oldest = $running[0]
                        $startedAt = Get-ObjectProperty -Object $oldest.finalValidationActivity -Name 'startedAt'
                        $ageText = ''
                        if (-not [string]::IsNullOrWhiteSpace("$startedAt")) {
                            $age = [DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($startedAt)
                            $ageText = " · $(Format-CompactElapsed -Elapsed $age)"
                        }
                        $operation = Get-ObjectProperty -Object $oldest.finalValidationActivity -Name 'operation'
                        if ([string]::IsNullOrWhiteSpace("$operation")) { $operation = 'bake/fit/review' }
                        $operation = ("$operation" `
                            -replace '^waiting for a final-validation worker$', 'wait lane' `
                            -replace '^queued for final bake and review$', 'start' `
                            -replace '^releasing unfinished speculative prefetch$', 'drop prefetch' `
                            -replace '^baking, fitting loops, and model review$', 'bake/fit/review' `
                            -replace '^baking and fitting$', 'bake/fit' `
                            -replace '^incomplete fit; trying next candidate$', 'fit incomplete→next' `
                            -replace '^candidate finished; continuing review$', 'next step' `
                            -replace '^model review$', 'review')
                        $detail = Get-ObjectProperty -Object $oldest.finalValidationActivity -Name 'detail'
                        $shortDetail = ''
                        if ("$detail" -match 'candidate\s+(\d+/\S+)') { $shortDetail = "cand $($Matches[1])" }
                        elseif ("$detail" -match 'status=([^\s]+)') { $shortDetail = "$($Matches[1])" }
                        $workText = " | $($running.Count) active"
                        if ($queued -gt 0) { $workText += ", $queued wait" }
                        $workText += ": $($oldest.exerciseName)$ageText · $operation"
                        if ($shortDetail) { $workText += " · $shortDetail" }
                    } else {
                        $names = @($pending | Select-Object -First 3 | ForEach-Object { $_.exerciseName }) -join ', '
                        $more = if ($pending.Count -gt 3) { " +$($pending.Count - 3)" } else { "" }
                        $workText = " | $($pending.Count) pending: $names$more"
                    }
                }
                return "Validating: $finished/$($eligible.Count)$metaText$workText"
            }
            "completed" {
                $completed = @($items | Where-Object { "$($_.status)" -eq "completed" }).Count
                return "Batch done: $completed/$($items.Count) kept"
            }
            default {
                $stageName = "$($checkpoint.stage)".Replace("_", " ")
                return "Batch $stageName$latestSuffix"
            }
        }
    } catch {
        return $null
    }
}

function Get-StagedWaveProgressLine {
    param([object]$Job)

    $activity = Get-StagedWaveActivityText -Job $Job
    if ([string]::IsNullOrWhiteSpace($activity)) {
        return $null
    }
    return "{0}." -f $activity.TrimEnd(".")
}

# Reads the stage field of a staged wave's checkpoint file for the drain
# loop's wave-overlap admission check. Uses an mtime-based cache (same
# pattern as Write-StagedWaveProgressUpdates) so polling every loop
# iteration stays cheap; the wave's 30s checkpoint heartbeat rewrites the
# file with the same stage, which the cache absorbs.
# Returns $null for non-wave jobs. Returns an empty string when no checkpoint
# exists yet or it cannot be parsed: a wave that just started has not written
# one, so callers must treat that as the earliest (overlap-blocking) stage.
function Get-StagedWaveCheckpointStage {
    param([object]$Job)

    if (-not ($Job.PSObject.Properties.Name -contains "IsStagedWave") -or -not $Job.IsStagedWave) {
        return $null
    }
    $checkpointPath = Join-Path $Job.WaveWorkspace "staged_wave_checkpoint.json"
    if (-not (Test-Path -LiteralPath $checkpointPath)) {
        return ""
    }
    $checkpointFile = Get-Item -LiteralPath $checkpointPath
    $checkpointVersion = "$($checkpointFile.LastWriteTimeUtc.Ticks)/$($checkpointFile.Length)"
    $cachedStage = $script:StagedWaveCheckpointStageCacheByPath[$checkpointPath]
    if ($null -ne $cachedStage -and $cachedStage.version -eq $checkpointVersion) {
        return "$($cachedStage.stage)"
    }
    try {
        $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw | ConvertFrom-ReconstructionJson
        $stage = "$($checkpoint.stage)"
        $script:StagedWaveCheckpointStageCacheByPath[$checkpointPath] = @{
            version = $checkpointVersion
            stage = $stage
        }
        return $stage
    } catch {
        return ""
    }
}

# Counts running jobs flagged with a boolean note property (IsStagedWave,
# IsStagedCompletion). Shared by the drain loop's lane accounting so the
# wave and completion budgets stay independent of each other.
function Get-FlaggedJobCount {
    param(
        [object[]]$Jobs,
        [string]$FlagPropertyName
    )

    if ($Jobs.Count -eq 0) {
        return 0
    }
    return @($Jobs | Where-Object {
        $_.PSObject.Properties.Name -contains $FlagPropertyName -and
        [bool]$_.PSObject.Properties[$FlagPropertyName].Value
    }).Count
}

function Test-VerifiedExclusiveGpuSplitPlacement {
    param([string]$Device, [string[]]$GpuRows)

    if ($Device -notmatch '^[1-9]\d*$') { return $false }
    $gpuUuids = @{}
    foreach ($gpuRow in $GpuRows) {
        $parts = ([string]$gpuRow).Split(',', 2)
        if ($parts.Count -eq 2) {
            $index = $parts[0].Trim()
            $uuid = $parts[1].Trim()
            if (-not [string]::IsNullOrWhiteSpace($uuid)) { $gpuUuids[$index] = $uuid }
        }
    }
    return (
        $gpuUuids.ContainsKey('0') -and $gpuUuids.ContainsKey($Device) -and
        $gpuUuids['0'] -ne $gpuUuids[$Device]
    )
}

function Test-StagedWaveOverlapAdmission {
    param(
        [object[]]$BakeRunningJobs,
        [int]$PendingLegacyBakeItemCount,
        [int]$MaxConcurrentStagedWaves,
        [int]$DownstreamLimit = 0,
        [switch]$ContinuousItems
    )

    $stagedWaveJobs = @($BakeRunningJobs | Where-Object {
        $_.PSObject.Properties.Name -contains "IsStagedWave" -and $_.IsStagedWave
    })
    $fullPipelineBakeJobs = @($BakeRunningJobs | Where-Object {
        -not ($_.PSObject.Properties.Name -contains "IsStagedWave" -and $_.IsStagedWave) -and
        -not ($_.PSObject.Properties.Name -contains "IsStagedCompletion" -and $_.IsStagedCompletion)
    })
    $allWavesInFinalValidation = $true
    $downstreamCount = 0
    foreach ($stagedWaveJob in $stagedWaveJobs) {
        if ($ContinuousItems -and $DownstreamLimit -eq 0) { break }
        $stage = Get-StagedWaveCheckpointStage -Job $stagedWaveJob
        if ($ContinuousItems) {
            if ($stage -in 'final_validation', 'completed') { $downstreamCount++ }
            continue
        }
        if ($stage -notin @("cpu_preparation", "generation_and_validation")) {
            $allWavesInFinalValidation = $false
            break
        }
    }
    $admitted = (
        $stagedWaveJobs.Count -lt ($MaxConcurrentStagedWaves + [Math]::Min($downstreamCount, $DownstreamLimit)) -and
        ($ContinuousItems -or $allWavesInFinalValidation) -and
        $fullPipelineBakeJobs.Count -eq 0 -and
        $PendingLegacyBakeItemCount -eq 0
    )
    return [pscustomobject]@{
        admitted = $admitted
        runningStagedWaveCount = $stagedWaveJobs.Count
        downstreamCount = $downstreamCount
    }
}

function Receive-StagedWaveReadyItems {
    param([object[]]$RunningJobs, [System.Collections.Queue]$CompletionQueue)

    foreach ($job in $RunningJobs) {
        if (-not ($job.PSObject.Properties.Name -contains 'IsStagedWave') -or -not $job.IsStagedWave) { continue }
        $checkpointPath = Join-Path $job.WaveWorkspace 'staged_wave_checkpoint.json'
        if (-not (Test-Path -LiteralPath $checkpointPath -PathType Leaf)) { continue }
        try {
            $checkpointFile = Get-Item -LiteralPath $checkpointPath
            $checkpointVersion = "$($checkpointFile.LastWriteTimeUtc.Ticks)/$($checkpointFile.Length)"
            if ($job.PSObject.Properties.Name -contains 'ReadyCheckpointVersion' -and
                $job.ReadyCheckpointVersion -eq $checkpointVersion) { continue }
            $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw | ConvertFrom-ReconstructionJson
        } catch { continue }
        if (-not ($job.PSObject.Properties.Name -contains 'CompletedExerciseIds')) {
            $job | Add-Member -MemberType NoteProperty -Name CompletedExerciseIds -Value @{}
        }
        foreach ($state in @($checkpoint.items)) {
            $exerciseId = "$($state.exerciseId)"
            if ("$($state.status)" -ne 'completed' -or $job.CompletedExerciseIds.ContainsKey($exerciseId)) { continue }
            $workItem = @($job.WorkItems | Where-Object { "$($_.exerciseId)" -eq $exerciseId }) | Select-Object -First 1
            if ($null -eq $workItem) { continue }
            Add-StagedWaveTimelineOutcome -WorkItem $workItem -WaveState $state
            $CompletionQueue.Enqueue($workItem)
            $job.CompletedExerciseIds[$exerciseId] = $true
        }
        $job | Add-Member -MemberType NoteProperty -Name ReadyCheckpointVersion -Value $checkpointVersion -Force
    }
}

function Write-StagedWaveProgressUpdates {
    param([object[]]$RunningJobs)

    foreach ($job in $RunningJobs) {
        if (-not ($job.PSObject.Properties.Name -contains "IsStagedWave") -or -not $job.IsStagedWave) {
            continue
        }
        $checkpointPath = Join-Path $job.WaveWorkspace "staged_wave_checkpoint.json"
        if (-not (Test-Path -LiteralPath $checkpointPath)) {
            continue
        }
        $checkpointVersion = (Get-Item -LiteralPath $checkpointPath).LastWriteTimeUtc.Ticks
        if (
            $script:LastStagedWaveCheckpointVersionByPath.ContainsKey($checkpointPath) -and
            $script:LastStagedWaveCheckpointVersionByPath[$checkpointPath] -eq $checkpointVersion
        ) {
            continue
        }
        $script:LastStagedWaveCheckpointVersionByPath[$checkpointPath] = $checkpointVersion
        try {
            $checkpoint = Get-Content -LiteralPath $checkpointPath -Raw | ConvertFrom-ReconstructionJson
            $events = @(Get-ObjectProperty -Object $checkpoint.metrics -Name 'sourceAttemptEvents')
            $eventKey = "$checkpointPath/source-attempts"
            $seen = if ($script:LastStagedWaveCheckpointVersionByPath.ContainsKey($eventKey)) {
                [int]$script:LastStagedWaveCheckpointVersionByPath[$eventKey]
            } else { 0 }
            for ($index = $seen; $index -lt $events.Count; $index++) {
                if ($events[$index]) { Write-Host $events[$index] }
            }
            $script:LastStagedWaveCheckpointVersionByPath[$eventKey] = $events.Count
        } catch { Write-Verbose "Source attempt events are not available yet." }
        $progressLine = Get-StagedWaveProgressLine -Job $job
        if ($progressLine) {
            Write-Host ("  {0}" -f $progressLine)
        }
    }
}

function Initialize-ExerciseRunLog {
    param(
        [string]$Path,
        [string]$RunId
    )

    $logDirectory = Split-Path -Parent $Path
    New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
    if (Test-Path -LiteralPath $Path) {
        $historyDirectory = Join-Path $logDirectory "log_history"
        New-Item -ItemType Directory -Force -Path $historyDirectory | Out-Null
        $historyName = "bake.{0}.{1}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss-fff"), $RunId
        Copy-Item -LiteralPath $Path -Destination (Join-Path $historyDirectory $historyName)
    }
    "[$(Get-Date -Format o)] workout-plan movement run started; run id $RunId" |
        Set-Content -LiteralPath $Path -Encoding UTF8
}

function Write-ProgressSnapshot {
    param(
        [string]$Stage = "movement generation",
        [datetime]$StartedAt = [datetime]::MinValue,
        [object[]]$RunningJobs,
        [int]$SuccessfulCount,
        [int]$UnsuccessfulCount,
        [int]$ProcessedCount,
        [int]$TotalCount,
        [int]$PendingCount,
        [switch]$DetailedLogs
    )

    $activeNames = @(
        $RunningJobs |
            ForEach-Object { Get-RunningJobExerciseNames -Job $_ } |
            Select-Object -Unique
    )
    $elapsedText = ""
    if ($StartedAt -ne [datetime]::MinValue) {
        $elapsedText = " after {0}." -f (Format-CompactElapsed -Elapsed ((Get-Date) - $StartedAt))
    }
    $remainingCount = [Math]::Max(0, $TotalCount - $ProcessedCount - $activeNames.Count)
    $status = "{0}/{1} movements ready" -f $SuccessfulCount, $TotalCount
    if ($UnsuccessfulCount -gt 0) {
        $status += ", $UnsuccessfulCount unresolved"
    }
    if ($remainingCount -gt 0) {
        $status += ", $remainingCount remaining"
    }
    $activityTexts = @(
        $RunningJobs |
            ForEach-Object { Get-StagedWaveActivityText -Job $_ -IncludeWorkerDetails } |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) }
    )
    if ($activityTexts.Count -gt 0) {
        $status += ". " + ($activityTexts -join "; ")
    } elseif ($activeNames.Count -gt 0) {
        $shownNames = @($activeNames | Select-Object -First 3)
        $nameText = $shownNames -join ", "
        if ($activeNames.Count -gt $shownNames.Count) {
            $nameText += ", and $($activeNames.Count - $shownNames.Count) more"
        }
        $status += ". Generating: $nameText"
    }
    Write-Host ($status + $elapsedText.TrimEnd(".") + ".")
    if ($DetailedLogs -and $activeNames.Count -gt 0) {
        Write-Host ("  active: {0}" -f ($activeNames -join ", "))
    }
    if (-not $DetailedLogs) {
        return
    }
    foreach ($job in $RunningJobs) {
        $isStagedWave = $job.PSObject.Properties.Name -contains "IsStagedWave" -and $job.IsStagedWave
        $logPath = if ($isStagedWave) {
            Join-Path $job.WaveWorkspace "wave.log"
        } else {
            $job.WorkItem.logPath
        }
        $latestLine = Get-LatestUsefulLogLine -Path $logPath -Detailed
        if ($latestLine) {
            $label = if ($isStagedWave) { "batch" } else { $job.WorkItem.exerciseName }
            Write-Host ("  {0}: {1}" -f $label, $latestLine)
        }
    }
}

if (-not $SharedLlamaServerOnly) {
$repoRoot = Get-RepoRoot
$script:MotionSourceIdentity = Get-MotionSourceIdentity -RepoRoot $repoRoot
Assert-MotionSourceIdentity `
    -Identity $script:MotionSourceIdentity `
    -AllowDirtyWorktree:$AllowDirtyWorktree
$script:MotionSourceIdentityFingerprint = @(
    [string]$script:MotionSourceIdentity.schemaVersion,
    [string]$script:MotionSourceIdentity.gitCommit,
    [string]$script:MotionSourceIdentity.gitStatusSha256,
    [string]$script:MotionSourceIdentity.gitTrackedDiffSha256,
    [string]$script:MotionSourceIdentity.gitUntrackedContentSha256,
    [string]$script:MotionSourceIdentity.gitSubmoduleWorktreeSha256
) -join ":"
$PythonCommand = Resolve-MotionPythonCommand $PythonCommand
switch ($SpeedProfile) {
    "fast" {
        if (-not $PSBoundParameters.ContainsKey("ResultsPerQuery")) { $ResultsPerQuery = 100 }
        if (-not $PSBoundParameters.ContainsKey("MaxCandidates")) { $MaxCandidates = 24 }
        if (-not $PSBoundParameters.ContainsKey("CandidateReviewBatchSize")) { $CandidateReviewBatchSize = 1 }
        if (-not $PSBoundParameters.ContainsKey("CandidateReviewTargetSuitableCount")) { $CandidateReviewTargetSuitableCount = 1 }
        if (-not $PSBoundParameters.ContainsKey("MaxCandidateReviewTargetSuitableCount")) { $MaxCandidateReviewTargetSuitableCount = $null }
        if (-not $PSBoundParameters.ContainsKey("VisionCandidatesPerExercise")) { $VisionCandidatesPerExercise = 12 }
        if (-not $PSBoundParameters.ContainsKey("VisionMaxChunksPerCandidate")) { $VisionMaxChunksPerCandidate = 2 }
        if (-not $PSBoundParameters.ContainsKey("PosePrefilterCandidatesPerExercise")) { $PosePrefilterCandidatesPerExercise = 24 }
        if (-not $PSBoundParameters.ContainsKey("PosePrefilterSampleFps")) { $PosePrefilterSampleFps = 2.0 }
        if (-not $PSBoundParameters.ContainsKey("FallbackCandidates")) { $FallbackCandidates = 6 }
        if (-not $PSBoundParameters.ContainsKey("MaxSourceWindowAttempts")) { $MaxSourceWindowAttempts = 4 }
        if (-not $PSBoundParameters.ContainsKey("MaxFinalOutputRejections")) { $MaxFinalOutputRejections = 0 }
        if (-not $PSBoundParameters.ContainsKey("NoExerciseNameRewrite")) { $NoExerciseNameRewrite = $true }
        if (-not $PSBoundParameters.ContainsKey("SemanticGateWithLlamaCpp") -and -not $PSBoundParameters.ContainsKey("SkipSemanticGate")) {
            $SemanticGateWithLlamaCpp = $true
        }
    }
    "max" {
        if (-not $PSBoundParameters.ContainsKey("MaxCandidates")) { $MaxCandidates = 6 }
        if (-not $PSBoundParameters.ContainsKey("CandidateReviewBatchSize")) { $CandidateReviewBatchSize = 4 }
        if (-not $PSBoundParameters.ContainsKey("CandidateReviewTargetSuitableCount")) { $CandidateReviewTargetSuitableCount = 1 }
        if (-not $PSBoundParameters.ContainsKey("MaxCandidateReviewTargetSuitableCount")) { $MaxCandidateReviewTargetSuitableCount = $null }
        if (-not $PSBoundParameters.ContainsKey("VisionCandidatesPerExercise")) { $VisionCandidatesPerExercise = 6 }
        if (-not $PSBoundParameters.ContainsKey("PosePrefilterCandidatesPerExercise")) { $PosePrefilterCandidatesPerExercise = 6 }
        if (-not $PSBoundParameters.ContainsKey("FallbackCandidates")) { $FallbackCandidates = 2 }
        if (-not $PSBoundParameters.ContainsKey("ReviewFrames")) { $ReviewFrames = 4 }
    }
}
if (
    -not $PSBoundParameters.ContainsKey("UseLlamaCppQueryPlanner") -and
    -not $PSBoundParameters.ContainsKey("SkipLlamaCppQueryPlanner") -and
    -not $PSBoundParameters.ContainsKey("UseDeepSeekQueryPlanner")
) {
    $UseLlamaCppQueryPlanner = $true
}
if ($SkipTwoScaleSourceValidation) {
    $TwoScaleSourceValidation = $false
} elseif (-not $PSBoundParameters.ContainsKey("TwoScaleSourceValidation")) {
    $TwoScaleSourceValidation = $true
}

if ($DeferAfterFirstAttempt) {
    $CandidateReviewTargetSuitableCount = 1
    $MaxCandidateReviewTargetSuitableCount = 1
    $FallbackCandidates = 0
    $MaxFinalOutputRejections = 0
    # Keep discovery breadth (single suitable source target), but allow one
    # orientation-diverse reconstruction fallback in the same staged wave.
    $MaxReconstructionCandidateAttempts = 2
    $CandidateWorkers = 1
}
if ($PSBoundParameters.ContainsKey("LlamaCppCtxSize") -and -not $PSBoundParameters.ContainsKey("LlamaCppFitCtx")) {
    $LlamaCppFitCtx = $LlamaCppCtxSize
}
Ensure-LlamaCppParallelContext
$llamaParallelSlots = if ($null -ne $LlamaCppParallel) { [Math]::Max(1, [int]$LlamaCppParallel) } else { 1 }
$visionLlmWorkersExplicit = $PSBoundParameters.ContainsKey("VisionLlmWorkers")
if (-not $PSBoundParameters.ContainsKey("ReviewLlmWorkers")) {
    $ReviewLlmWorkers = [Math]::Max(1, $llamaParallelSlots)
}
if (-not $PSBoundParameters.ContainsKey("SegmentClassificationWorkers")) {
    $SegmentClassificationWorkers = [Math]::Max(1, $llamaParallelSlots)
}
if (-not $PSBoundParameters.ContainsKey("SemanticGateLlmWorkers")) {
    $SemanticGateLlmWorkers = [Math]::Max(1, $llamaParallelSlots)
}
if (-not $PSBoundParameters.ContainsKey("VisionDownloadWorkers")) {
    $VisionDownloadWorkers = [Math]::Max(8, [Math]::Min(16, $llamaParallelSlots * 2))
}
$resolvedWorkoutPlanJson = Resolve-StrictPath $WorkoutPlanJson
if ([string]::IsNullOrWhiteSpace($SourceReferenceMappingJson)) {
    $retainedMappingPath = Join-Path $WorkspaceRoot "source_reference_mapping.json"
    if (Test-Path -LiteralPath $retainedMappingPath -PathType Leaf) {
        $SourceReferenceMappingJson = $retainedMappingPath
    }
}
if (-not [string]::IsNullOrWhiteSpace($EquipmentJson)) {
    $EquipmentJson = Resolve-StrictPath $EquipmentJson
}
$recoveredExclusions = Add-UnboundExclusionArguments `
    -WorkspaceRoots $ExcludeCandidatesFromWorkspaceRoot `
    -CandidateJsonPaths $ExcludeYoutubeCandidatesJson `
    -VideoIds $ExcludeYoutubeVideoId `
    -Urls $ExcludeYoutubeUrl `
    -UnboundArguments $RemainingArguments
$ExcludeCandidatesFromWorkspaceRoot = $recoveredExclusions.workspaceRoots
$ExcludeYoutubeCandidatesJson = $recoveredExclusions.candidateJsonPaths
$ExcludeYoutubeVideoId = $recoveredExclusions.videoIds
$ExcludeYoutubeUrl = $recoveredExclusions.urls
$resolvedExcludeCandidatesFromWorkspaceRoot = Resolve-StrictPathList -PathValues $ExcludeCandidatesFromWorkspaceRoot
$resolvedExcludeYoutubeCandidatesJson = Resolve-StrictPathList -PathValues $ExcludeYoutubeCandidatesJson
$onlyExerciseSlugSet = ConvertTo-SlugSet -Values $OnlyExerciseSlug
$onlyExerciseIdSet = ConvertTo-StringSet -Values $OnlyExerciseId
$onlyExerciseNameSet = ConvertTo-StringSet -Values $OnlyExerciseName
$hasExerciseFilter = (
    $onlyExerciseSlugSet.Count -gt 0 -or
    $onlyExerciseIdSet.Count -gt 0 -or
    $onlyExerciseNameSet.Count -gt 0
)

# Resolve target definitions before creating workspace state or starting any
# GPU-backed service. The per-exercise plans below are emitted from this
# enriched list; sourcePlanPath and package export still point at the original.
$resolvedApprovedExerciseDefinitionsJson = $null
if (-not [string]::IsNullOrWhiteSpace($ApprovedExerciseDefinitionsJson)) {
    $resolvedApprovedExerciseDefinitionsJson = Resolve-StrictPath $ApprovedExerciseDefinitionsJson
}
$movementRunId = if ([string]::IsNullOrWhiteSpace($InvocationRunId)) { [guid]::NewGuid().ToString("N") } else { $InvocationRunId }
$sourceReviewTurnId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $movementRunId } else { $LibraryRunId }
$definitionPreflightDirectory = Join-Path ([System.IO.Path]::GetTempPath()) ("exercise-motion-definition-preflight-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $definitionPreflightDirectory | Out-Null
$definitionPreflightListPath = Join-Path $definitionPreflightDirectory "workout_plan_exercises.json"
$definitionPreflightEffectivePlanPath = Join-Path $definitionPreflightDirectory "effective_workout_plan.json"
$definitionPreflightReportPath = Join-Path $definitionPreflightDirectory "definition_readiness_report.json"
$resolvedGenerationPlanJson = $resolvedWorkoutPlanJson
$sourceReferenceBuilderArguments = @{}
$sourceReferenceMappingSha256 = $null
$persistedMappingPath = $null
if (-not [string]::IsNullOrWhiteSpace($SourceReferenceMappingJson)) {
    $SourceReferenceMappingJson = Resolve-StrictPath $SourceReferenceMappingJson
    $normalizedMappingPath = Join-Path $definitionPreflightDirectory "source_reference_mapping.json"
    $normalizeMappingCode = @'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
document = json.loads(path.read_text(encoding='utf-8-sig'))
for binding in document.get('bindings', []):
    for key in ('sourcePlanPath', 'approvalPath'):
        if key in binding:
            binding[key] = str((path.parent / Path(binding[key])).resolve())
Path(sys.argv[2]).write_text(json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2), encoding='utf-8')
'@
    Invoke-PythonModule -Arguments @("-c", $normalizeMappingCode, $SourceReferenceMappingJson, $normalizedMappingPath)
    $SourceReferenceMappingJson = $normalizedMappingPath
    $sourceReferenceMappingSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $SourceReferenceMappingJson).Hash
    $sourceReferenceBuilderArguments.SourceReferenceMappingJson = $SourceReferenceMappingJson
    $resolvedGenerationPlanJson = Join-Path $definitionPreflightDirectory "source_reference_generation_plan.json"
    $referencePlanCode = "import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); from build_workout_plan_movement_package import source_reference_generation_plan; plan=source_reference_generation_plan(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8-sig')),Path(sys.argv[3])); Path(sys.argv[4]).write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf-8')"
    Invoke-PythonModule -Arguments @("-c", $referencePlanCode, $PSScriptRoot, $resolvedWorkoutPlanJson, $SourceReferenceMappingJson, $resolvedGenerationPlanJson)
    $referencePlan = Get-Content -LiteralPath $resolvedGenerationPlanJson -Raw | ConvertFrom-ReconstructionJson
    foreach ($binding in $referencePlan.motionSourceReferenceBindings) {
        if ($onlyExerciseIdSet.Contains([string]$binding.targetDefinitionId)) {
            $onlyExerciseIdSet[([string]$binding.sourceReferenceDefinitionId).ToLowerInvariant()] = $true
        }
        if ($onlyExerciseNameSet.Contains([string]$binding.targetExerciseName)) {
            $onlyExerciseNameSet[([string]$binding.sourceReferenceExerciseName).ToLowerInvariant()] = $true
        }
        if ($onlyExerciseSlugSet.Contains((ConvertTo-Slug ([string]$binding.targetExerciseName)))) {
            $onlyExerciseSlugSet[(ConvertTo-Slug ([string]$binding.sourceReferenceExerciseName))] = $true
        }
    }
}
$listArgs = @(
    "-m", "exercise_motion_pkg.cli",
    "list-workout-plan-exercises",
    "--workout-plan-json", $resolvedGenerationPlanJson,
    "--definition-effective-plan-json", $definitionPreflightEffectivePlanPath,
    "--definition-readiness-report-json", $definitionPreflightReportPath,
    "--source-budget-workspace-root", ([System.IO.Path]::GetFullPath($WorkspaceRoot)),
    "--source-review-turn-id", $sourceReviewTurnId,
    "--source-review-timeout-seconds", "$SourceReviewTimeoutSeconds",
    "--exercise-timeout-seconds", "$ExerciseTimeoutSeconds",
    "--max-source-window-attempts", "$MaxSourceWindowAttempts",
    "--out-json", $definitionPreflightListPath
)
if (-not [string]::IsNullOrWhiteSpace($EquipmentJson)) {
    $listArgs += @("--equipment-json", $EquipmentJson)
}
if ($IncludeDisabled) {
    $listArgs += "--include-disabled"
}
if ($resolvedApprovedExerciseDefinitionsJson) {
    $listArgs += @("--approved-exercise-definitions-json", $resolvedApprovedExerciseDefinitionsJson)
}
Invoke-PythonModule -Arguments $listArgs
$exerciseList = Get-Content -LiteralPath $definitionPreflightListPath -Raw | ConvertFrom-ReconstructionJson
if (-not $exerciseList.exercises -or $exerciseList.exercises.Count -eq 0) {
    throw "No exercises were found in the workout plan: $resolvedWorkoutPlanJson"
}

$selectedDefinitionExerciseCount = 0
$readyDefinitionExerciseCount = 0
$readySourceReviewBudgetExerciseCount = 0
$preflightSlugCounts = @{}
foreach ($exercise in $exerciseList.exercises) {
    $exerciseName = [string]($exercise.exerciseName ?? $exercise.name ?? $exercise.id ?? "exercise")
    $exerciseId = [string]($exercise.exerciseId ?? $exercise.id ?? (ConvertTo-Slug $exerciseName))
    $sourceExerciseName = [string]($exercise.sourceExerciseName ?? "")
    $equipmentQualifiedExerciseName = [string]($exercise.equipmentQualifiedExerciseName ?? "")
    $exerciseSlug = ConvertTo-Slug ([string]($exercise.slug ?? $exerciseId ?? $exerciseName))
    if ($preflightSlugCounts.ContainsKey($exerciseSlug)) {
        $preflightSlugCounts[$exerciseSlug] += 1
        $exerciseSlug = "$exerciseSlug-$($preflightSlugCounts[$exerciseSlug])"
    } else {
        $preflightSlugCounts[$exerciseSlug] = 1
    }
    $matchesFilter = -not $hasExerciseFilter
    if ($hasExerciseFilter) {
        $nameKeys = @($exerciseName, $sourceExerciseName, $equipmentQualifiedExerciseName) |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
            ForEach-Object { $_.Trim().ToLowerInvariant() }
        $slugKeys = @($exerciseSlug)
        foreach ($slugName in @($sourceExerciseName, $equipmentQualifiedExerciseName)) {
            if (-not [string]::IsNullOrWhiteSpace($slugName)) { $slugKeys += ConvertTo-Slug $slugName }
        }
        $matchesFilter = $onlyExerciseIdSet.ContainsKey($exerciseId.Trim().ToLowerInvariant()) -or
            (@($nameKeys | Where-Object { $onlyExerciseNameSet.ContainsKey($_) }).Count -gt 0) -or
            (@($slugKeys | Where-Object { $onlyExerciseSlugSet.ContainsKey($_) }).Count -gt 0)
    }
    if (-not $matchesFilter) { continue }
    $selectedDefinitionExerciseCount += 1
    if ($exercise.definitionReadiness.status -eq "ready") {
        $readyDefinitionExerciseCount += 1
        if ($exercise.sourceReviewBudgetReadiness.ready -eq $true) {
            $readySourceReviewBudgetExerciseCount += 1
        }
    }
}
if ($selectedDefinitionExerciseCount -eq 0) {
    if ($hasExerciseFilter) {
        throw "No exercises matched the supplied OnlyExerciseSlug/OnlyExerciseId/OnlyExerciseName filters."
    }
    throw "No exercises were queued for movement generation."
}
$hasSelectedReadyDefinitionTargets = $readyDefinitionExerciseCount -gt 0
$hasSelectedReadySourceReviewTargets = $readySourceReviewBudgetExerciseCount -gt 0
$definitionReadinessReport = $exerciseList.definitionReadiness

if ($ExerciseWorkers -lt 1) {
    throw "ExerciseWorkers must be at least 1."
}
$posePrefilterEnabled = $PosePrefilter -or -not $SkipPosePrefilter
if ($posePrefilterEnabled -and $hasSelectedReadySourceReviewTargets) {
    $PosePrefilterDevice = Resolve-CudaPosePrefilterDevice $PosePrefilterDevice
}
if ($hasSelectedReadySourceReviewTargets) {
    $runtimeChecks = @("-m", "exercise_motion_pkg.runtime_preflight")
    if (-not $RequireReconstructionCache) { $runtimeChecks += @("--docker-image", $ReconstructionDockerImage) }
    if (-not $posePrefilterEnabled) { $runtimeChecks += "--skip-pose" }
    if ($SkipPreReconstructionSourceValidation -and $SkipVisionRanking) { $runtimeChecks += "--skip-scene" }
    Invoke-PythonModule -Arguments $runtimeChecks
}
$posePrefilterUsesGpu = $posePrefilterEnabled
$effectiveLlamaCppBackend = if ([string]::IsNullOrWhiteSpace($LlamaCppBackend)) { "gpu" } else { $LlamaCppBackend.Trim().ToLowerInvariant() }
$llamaCppDiscoveryUsesGpu = (
    ($effectiveLlamaCppBackend -ne "cpu") -and
    (
        -not $SkipVisionRanking -or
        ($SemanticGateWithLlamaCpp -or -not $SkipSemanticGate) -or
        ($UseLlamaCppQueryPlanner -and -not $SkipLlamaCppQueryPlanner -and -not $UseDeepSeekQueryPlanner)
    )
)
$gpuDiscoveryStages = @()
if ($posePrefilterUsesGpu) {
    $gpuDiscoveryStages += "yolo_pose_prefilter"
}
if ($llamaCppDiscoveryUsesGpu) {
    $gpuDiscoveryStages += "llama_cpp_discovery"
}
$discoveryUsesGpu = $gpuDiscoveryStages.Count -gt 0
$gpuLockSetting = "$env:EXERCISE_MOTION_GPU_LOCK".Trim().ToLowerInvariant()
$globalGpuLockEnabled = [string]::IsNullOrWhiteSpace($gpuLockSetting) -or $gpuLockSetting -notin @("0", "false", "off", "no")
$defaultGpuRows = @()
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $defaultGpuRows = @(& nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>$null)
}
$secondaryGpuDevice = "$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE".Trim()
if ([string]::IsNullOrWhiteSpace($secondaryGpuDevice)) {
    $secondaryGpuDevice = '1'
}
$useDualGpuDefaults = (
    (Test-VerifiedExclusiveGpuSplitPlacement -Device $secondaryGpuDevice -GpuRows $defaultGpuRows) -and
    -not $SkipWarmGvhmrWorker -and -not $RequireReconstructionCache -and -not $SkipVisionRanking -and
    (-not $PSBoundParameters.ContainsKey('StagedWaveSize') -or $StagedWaveSize -gt 0) -and
    (-not $PSBoundParameters.ContainsKey('SharedLlamaServer') -or $SharedLlamaServer) -and
    (-not $PSBoundParameters.ContainsKey('GvhmrStageSplit') -or $GvhmrStageSplit)
)
if ($useDualGpuDefaults) {
    $env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE = $secondaryGpuDevice
    if (-not $PSBoundParameters.ContainsKey('StagedWaveSize')) { $StagedWaveSize = 8 }
    $SharedLlamaServer = $true
    $parallelFeatures = $useBasalt -and $secondaryGpuDevice -eq '1' -and
        -not $PSBoundParameters.ContainsKey('GvhmrStageSplit') -and $ReconstructionDockerGpus -eq 'all' -and
        $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE -ne 'toolkit' -and
        ($null -eq $env:EXERCISE_MOTION_VITPOSE_GPU_DEVICE -or $env:EXERCISE_MOTION_VITPOSE_GPU_DEVICE -eq '0')
    $GvhmrStageSplit = -not $parallelFeatures
    if ($useBasalt -and -not $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE) {
        $env:EXERCISE_MOTION_DOCKER_NVIDIA_MODE = 'devices'
    }
    if ($parallelFeatures) {
        $env:EXERCISE_MOTION_GVHMR_FEATURE_DEVICES = "$secondaryGpuDevice,0"
        # The persistent service owns per-resource admission on the verified split.
        if ($globalGpuLockEnabled -and -not $PSBoundParameters.ContainsKey('MaxConcurrentStagedWaves')) {
            $MaxConcurrentStagedWaves = 2
        }
        Write-Host "Dual-GPU defaults: Basalt overlap, combined GVHMR worker with HMR2 on GPU 1 and ViTPose on GPU 0, staged concurrency setting $MaxConcurrentStagedWaves."
    } else {
        Write-Host "Dual-GPU defaults: primary GPU 0, preprocessing GPU $secondaryGpuDevice, shared inference and staged reconstruction."
    }
}
$exclusiveGpuDevice = "$env:EXERCISE_MOTION_EXCLUSIVE_GPU_DEVICE".Trim()
$verifiedExclusiveGpuSplit = $false
if (
    $hasSelectedReadyDefinitionTargets -and $SharedLlamaServer -and $StagedWaveSize -gt 0 -and $globalGpuLockEnabled -and
    $exclusiveGpuDevice -match '^[1-9]\d*$'
) {
    $placementRows = @(& nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits 2>$null)
    $verifiedExclusiveGpuSplit = Test-VerifiedExclusiveGpuSplitPlacement `
        -Device $exclusiveGpuDevice -GpuRows $placementRows
}
$effectiveGpuDiscoveryBakeOverlap = if (
    $SharedLlamaServer -and $StagedWaveSize -gt 0 -and
    ($MaxConcurrentStagedWaves -gt 1 -or $verifiedExclusiveGpuSplit) -and
    $GpuDiscoveryBakeOverlap -ne 'avoid'
) {
    # Shared discovery coordinates CUDA prefilter handoffs and counts VLM calls.
    # A verified exclusive lane also separates discovery/llama GPU 0 from
    # reconstruction GPU N, even when staged-wave concurrency remains one.
    'allow'
} elseif ($discoveryUsesGpu -and $globalGpuLockEnabled) {
    # The shared GPU lock serializes CUDA model residency across processes.
    # Scheduling both lanes together only makes one side wait while retaining
    # a resident llama.cpp session, which blocks the bake-side pose/source work.
    # Once a staged wave is ready, request a discovery checkpoint and let that
    # worker exit before launching the bake. CPU-only discovery can overlap.
    if ($GpuDiscoveryBakeOverlap -eq "allow") {
        Write-Warning "GPU discovery/bake overlap was requested, but the shared GPU lock is enabled. Serializing these stages avoids lock contention and model handoff stalls."
    }
    "avoid"
} elseif ($GpuDiscoveryBakeOverlap -eq "auto") {
    if ($discoveryUsesGpu) { "avoid" } else { "allow" }
} else {
    $GpuDiscoveryBakeOverlap
}
$avoidGpuDiscoveryBakeOverlap = $effectiveGpuDiscoveryBakeOverlap -eq "avoid"
$defaultDiscoveryWorkerCap = if ($posePrefilterUsesGpu) { 1 } else { 4 }
$resolvedDiscoveryWorkers = if ($null -ne $DiscoveryWorkers) { [int]$DiscoveryWorkers } else { [Math]::Max(1, [Math]::Min($defaultDiscoveryWorkerCap, $llamaParallelSlots)) }
$resolvedBakeWorkers = if ($null -ne $BakeWorkers) { [int]$BakeWorkers } else { 1 }
if ($resolvedDiscoveryWorkers -lt 1) {
    throw "DiscoveryWorkers must be at least 1."
}
if ($resolvedBakeWorkers -lt 1) {
    throw "BakeWorkers must be at least 1."
}
if ($PrefetchWorkers -lt 1) {
    throw "PrefetchWorkers must be at least 1."
}
if ($PrefetchQueueDepth -lt 1) {
    throw "PrefetchQueueDepth must be at least 1."
}
if ($StagedWaveSize -lt 0) {
    throw "StagedWaveSize must be 0 (disabled) or at least 1."
}
$stagedWavesEnabled = $StagedWaveSize -gt 0
if ($ProgressIntervalSeconds -lt 1) {
    throw "ProgressIntervalSeconds must be at least 1."
}
if ($CandidateReviewTargetSuitableCount -lt 1) {
    throw "CandidateReviewTargetSuitableCount must be at least 1."
}
if ($MaxSelectedResults -lt 1) {
    throw "MaxSelectedResults must be at least 1."
}
$resolvedMaxCandidateReviewTargetSuitableCount = if ($null -ne $MaxCandidateReviewTargetSuitableCount) {
    [Math]::Max([int]$MaxCandidateReviewTargetSuitableCount, $MaxSelectedResults)
} else {
    0
}
$initialTargetSuitableCount = [Math]::Max($CandidateReviewTargetSuitableCount, $MaxSelectedResults)
if ($resolvedMaxCandidateReviewTargetSuitableCount -gt 0 -and $resolvedMaxCandidateReviewTargetSuitableCount -lt $initialTargetSuitableCount) {
    throw "MaxCandidateReviewTargetSuitableCount must be greater than or equal to CandidateReviewTargetSuitableCount and MaxSelectedResults."
}

if ([string]::IsNullOrWhiteSpace($BodyModelRoot)) {
    $BodyModelRoot = Join-Path $repoRoot "third_party/GVHMR/inputs/checkpoints/body_models"
}

$resolvedBodyModelRoot = Resolve-StrictPath $BodyModelRoot

}

function Assert-StagedWaveWorkspaceIsQuiescent {
    param([string]$WorkspaceRoot)

    $queueRoot = Join-Path (Join-Path $WorkspaceRoot "staged-wave-services") "v1"
    if (-not (Test-Path -LiteralPath $queueRoot -PathType Container)) {
        return
    }

    Invoke-WithStagedWaveAdmissionLock -QueueRoot $queueRoot -Operation {
        $pendingPaths = @(
            Get-ChildItem -LiteralPath (Join-Path $queueRoot "requests") `
                -Filter "*.json" -File -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName }
        )
        $processingPaths = @(
            Get-ChildItem -LiteralPath (Join-Path $queueRoot "processing") `
                -Filter "*.json" -File -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName }
        )
        $ambiguousPaths = @(
            Get-ChildItem -LiteralPath (Join-Path $queueRoot "ambiguous") `
                -Filter "*.json" -File -ErrorAction SilentlyContinue |
                ForEach-Object { $_.FullName }
        )
        $service = Get-StagedBakeQueueServiceState -QueueRoot $queueRoot
        if (($processingPaths.Count -gt 0 -or $pendingPaths.Count -gt 0) -and $service.processState -eq "stopped") {
            # Recovery takes the worker lease and never executes queued generation.
            & $PythonCommand -m exercise_motion_pkg.staged_wave_service --queue-root $queueRoot --recover-only
            if ($LASTEXITCODE -ne 0) {
                throw "Staged-wave queue recovery failed; retained records were not cleared: $queueRoot"
            }
            $processingPaths = @(Get-ChildItem -LiteralPath (Join-Path $queueRoot "processing") -Filter "*.json" -File | ForEach-Object { $_.FullName })
            $pendingPaths = @(Get-ChildItem -LiteralPath (Join-Path $queueRoot "requests") -Filter "*.json" -File | ForEach-Object { $_.FullName })
            $ambiguousPaths = @(Get-ChildItem -LiteralPath (Join-Path $queueRoot "ambiguous") -Filter "*.json" -File | ForEach-Object { $_.FullName })
        }
        $workerState = $service.state
        $workerBusy = $false
        if ($service.matchingProcess) {
            $workerBusy = (
                -not $service.healthy -or
                [string]$workerState.status -ne "idle" -or
                -not [string]::IsNullOrWhiteSpace([string]$workerState.currentRequestId) -or
                -not [string]::IsNullOrWhiteSpace([string]$workerState.currentWaveId)
            )
        }

        if ($ambiguousPaths.Count -gt 0) {
            Write-Warning "Retaining $($ambiguousPaths.Count) terminal ambiguous staged-wave request(s) for inspection; they will not be replayed."
        }
        if ($pendingPaths.Count -gt 0 -or $processingPaths.Count -gt 0 -or $workerBusy) {
            $evidence = @($pendingPaths) + @($processingPaths)
            if ($workerBusy -and $workerState) {
                $evidence += "worker pid=$($workerState.pid) status=$($workerState.status) request=$($workerState.currentRequestId) wave=$($workerState.currentWaveId)"
            }
            throw "Motion workspace '$WorkspaceRoot' has staged-wave work that is pending, active, ambiguous, or unverifiable. Resolve this queue before starting a new run: $($evidence -join '; ')"
        }
    }
}

function Acquire-MotionWorkspaceLease {
    param([string]$WorkspaceRoot)

    [System.IO.Directory]::CreateDirectory($WorkspaceRoot) | Out-Null
    $lockPath = Join-Path $WorkspaceRoot ".motion_workspace.lock"
    $ownerPath = Join-Path $WorkspaceRoot ".motion_workspace.owner.json"
    try {
        $stream = [System.IO.FileStream]::new(
            $lockPath,
            [System.IO.FileMode]::OpenOrCreate,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
    } catch [System.IO.IOException] {
        $owner = "owner metadata unavailable"
        try {
            if (Test-Path -LiteralPath $ownerPath) {
                $owner = (Get-Content -LiteralPath $ownerPath -Raw -ErrorAction Stop).Trim()
            }
        } catch {
        }
        throw "Motion workspace '$WorkspaceRoot' is already owned by another run. Owner: $owner"
    }

    if (Test-Path -LiteralPath $ownerPath -PathType Leaf) {
        try {
            $previousOwner = Get-Content -LiteralPath $ownerPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
            if ($null -eq $previousOwner -or
                $previousOwner -isnot [System.Management.Automation.PSCustomObject] -or
                [string]::IsNullOrWhiteSpace([string]$previousOwner.ownerToken)) {
                throw "Motion service session '$WorkspaceRoot' has incomplete previous owner evidence; refusing to replace it."
            }
            $previousRuntime = Get-ObjectProperty -Object $previousOwner -Name "runtimeOwner"
            if ($null -ne $previousRuntime) {
                $runtimeState = Get-MotionServiceRuntimeState -RuntimeOwner $previousRuntime
                if ($runtimeState -ne "stopped") {
                    $stream.Dispose()
                    throw "Motion service session '$WorkspaceRoot' is retained by a previous owner; runtime state is $runtimeState. Owner: $($previousOwner | ConvertTo-Json -Compress -Depth 8)"
                }
            }
        } catch {
            if ($null -ne $stream) { $stream.Dispose() }
            throw
        }
    }

    try {
        Assert-StagedWaveWorkspaceIsQuiescent -WorkspaceRoot $WorkspaceRoot
    } catch {
        $stream.Dispose()
        throw
    }

    $ownerToken = [guid]::NewGuid().ToString("N")
    $owner = [ordered]@{
        schemaVersion = 1
        pid = $PID
        stage = "run_exercise_motion_workout_plan"
        workspaceRoot = $WorkspaceRoot
        ownerToken = $ownerToken
        acquiredAtUtc = [DateTime]::UtcNow.ToString("o")
    }
    $ownerJson = $owner | ConvertTo-Json -Compress
    $ownerTempPath = "$ownerPath.$ownerToken.tmp"
    try {
        $lockBytes = [System.Text.Encoding]::UTF8.GetBytes($ownerJson)
        $stream.SetLength(0)
        $stream.Write($lockBytes, 0, $lockBytes.Length)
        $stream.Flush($true)
        [System.IO.File]::WriteAllText(
            $ownerTempPath,
            $ownerJson + [Environment]::NewLine,
            [System.Text.UTF8Encoding]::new($false)
        )
        Move-Item -LiteralPath $ownerTempPath -Destination $ownerPath -Force
    } catch {
        $stream.Dispose()
        Remove-Item -LiteralPath $ownerTempPath -Force -ErrorAction SilentlyContinue
        throw
    }
    return [pscustomobject]@{
        stream = $stream
        ownerPath = $ownerPath
        ownerToken = $ownerToken
    }
}

function Release-MotionWorkspaceLease {
    param(
        [object]$Lease,
        [switch]$PreserveOwner
    )

    if ($null -eq $Lease) {
        return
    }
    try {
        if (Test-Path -LiteralPath $Lease.ownerPath) {
            $owner = Get-Content -LiteralPath $Lease.ownerPath -Raw -ErrorAction SilentlyContinue |
                ConvertFrom-ReconstructionJson -ErrorAction SilentlyContinue
            if ($owner -and "$($owner.ownerToken)" -eq "$($Lease.ownerToken)") {
                if (-not $PreserveOwner) {
                    $runtimeOwner = Get-ObjectProperty -Object $owner -Name "runtimeOwner"
                    if ($null -ne $runtimeOwner -and
                        (Get-MotionServiceRuntimeState -RuntimeOwner $runtimeOwner) -ne "stopped") {
                        Write-Warning "Preserving workspace lease evidence at '$($Lease.ownerPath)' because the owned service shutdown is unconfirmed."
                    } else {
                        Remove-Item -LiteralPath $Lease.ownerPath -Force -ErrorAction SilentlyContinue
                    }
                } else {
                    Write-Warning "Preserving workspace lease evidence at '$($Lease.ownerPath)' because shutdown was not confirmed."
                }
            }
        }
    } finally {
        if ($null -ne $Lease.stream) {
            $Lease.stream.Dispose()
        }
    }
}

function Acquire-MotionServiceSessionLease {
    param(
        [string]$SessionDirectory,
        [string]$Stage
    )

    $normalizedSession = [System.IO.Path]::GetFullPath($SessionDirectory).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
    )
    $normalizedWorkspace = [System.IO.Path]::GetFullPath($resolvedWorkspaceRoot).TrimEnd(
        [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
    )
    if ([string]::Equals($normalizedSession, $normalizedWorkspace, [StringComparison]::OrdinalIgnoreCase)) {
        return $null
    }
    if ($script:MotionServiceSessionLeases.ContainsKey($normalizedSession)) {
        $existingLease = $script:MotionServiceSessionLeases[$normalizedSession]
        $existingRuntimeState = Get-MotionServiceRuntimeState -RuntimeOwner $existingLease.runtimeOwner
        if ($existingRuntimeState -ne "stopped") {
            throw "Motion service session is already owned by this run and its service is not confirmed stopped (runtime state: $existingRuntimeState): $normalizedSession"
        }
        # Reuse the held OS lease for an in-run restart. Releasing and
        # reacquiring here would create a gap in which another process could
        # claim the session between two service generations.
        return $normalizedSession
    }
    $lease = Acquire-MotionWorkspaceLease -WorkspaceRoot $normalizedSession
    $lease | Add-Member -NotePropertyName "runtimeOwner" -NotePropertyValue $null -Force
    $script:MotionServiceSessionLeases[$normalizedSession] = $lease
    return $normalizedSession
}

function Release-MotionServiceSessionLease {
    param([string]$SessionDirectory)

    $lease = $null
    $releaseLease = $false
    if ([string]::IsNullOrWhiteSpace($SessionDirectory)) {
        # A service may deliberately share the top-level workspace directory;
        # the outer run lease owns the handle in that case.
        $lease = $script:MotionWorkspaceLease
    } elseif ($script:MotionServiceSessionLeases.ContainsKey($SessionDirectory)) {
        $lease = $script:MotionServiceSessionLeases[$SessionDirectory]
        $script:MotionServiceSessionLeases.Remove($SessionDirectory)
        $releaseLease = $true
    }
    if ($null -eq $lease) {
        return "stopped"
    }

    $runtimeOwner = $lease.runtimeOwner
    if ($null -eq $runtimeOwner -and (Test-Path -LiteralPath $lease.ownerPath -PathType Leaf)) {
        try {
            $owner = Get-Content -LiteralPath $lease.ownerPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
            $runtimeOwner = Get-ObjectProperty -Object $owner -Name "runtimeOwner"
        } catch {
            $runtimeOwner = $null
        }
    }
    $runtimeState = Get-MotionServiceRuntimeState -RuntimeOwner $runtimeOwner
    if ($runtimeState -eq "stopped") {
        $ownerCleared = $true
        if ($null -ne $runtimeOwner) {
            try {
                Write-MotionWorkspaceLeaseOwner `
                    -Lease $lease `
                    -RuntimeOwner $runtimeOwner `
                    -ServiceState "stopped" `
                    -ClearRuntimeOwner
            } catch {
                $ownerCleared = $false
                Write-Warning "Could not clear stopped service ownership evidence for '$SessionDirectory': $($_.Exception.Message)"
            }
        }
        if ($releaseLease) {
            if ($ownerCleared) {
                Release-MotionWorkspaceLease -Lease $lease
            } else {
                # Keep any stale marker intact; the next owner can safely
                # confirm the recorded child is gone before replacing it.
                Release-MotionWorkspaceLease -Lease $lease -PreserveOwner
            }
        }
        return "stopped"
    }

    try {
        Write-MotionWorkspaceLeaseOwner `
            -Lease $lease `
            -RuntimeOwner $runtimeOwner `
            -ServiceState "shutdown_unconfirmed"
    } catch {
        Write-Warning "Could not persist shutdown evidence for '$SessionDirectory': $($_.Exception.Message)"
    }
    if ($releaseLease) {
        # Closing the OS handle is unavoidable when the run exits. Keep the
        # durable owner record so a later acquisition probes the child before
        # it can replace that record or start a second service.
        Release-MotionWorkspaceLease -Lease $lease -PreserveOwner
    }
    Write-Warning "Retaining service session '$SessionDirectory' because shutdown is unconfirmed (runtime state: $runtimeState)."
    return $runtimeState
}

if ($SharedLlamaServerOnly -and $AttachExistingSharedLlamaServer) {
    throw "-AttachExistingSharedLlamaServer cannot be combined with -SharedLlamaServerOnly."
}
if ($SharedLlamaServerOnly) {
    if (-not $SharedLlamaServer) {
        throw "-SharedLlamaServerOnly requires -SharedLlamaServer."
    }
    $sharedSessionDir = [System.IO.Path]::GetFullPath((Get-SharedLlamaSessionDir))
    New-Item -ItemType Directory -Force -Path $sharedSessionDir | Out-Null
    $resolvedWorkspaceRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $sharedSessionDir))
    $script:MotionWorkspaceLease = $null
    $script:MotionServiceSessionLeases = @{}
    $sharedLlamaServerInstance = $null
    try {
        while ($true) {
            if (Test-MotionRunCancelRequested) {
                break
            }
            $handoffActive = Test-SharedLlamaExclusiveHandoffActive -SessionDir $sharedSessionDir
            if ($null -ne $sharedLlamaServerInstance) {
                $ownerState = Get-MotionServiceRuntimeState -RuntimeOwner $sharedLlamaServerInstance.runtimeOwner
                if ($ownerState -eq "stopped") {
                    $sharedLlamaServerInstance = $null
                } elseif ($ownerState -ne "running") {
                    throw "Shared llama.cpp process ownership became unverified; refusing automatic restart: $sharedSessionDir"
                } else {
                    Update-SharedLlamaServerHeartbeat -SessionDir $sharedSessionDir
                }
            }
            if ($null -eq $sharedLlamaServerInstance -and -not $handoffActive) {
                $sharedLlamaServerInstance = Start-SharedLlamaServer -SessionDir $sharedSessionDir
                if ($null -ne $sharedLlamaServerInstance) {
                    Write-Host ("Shared inference supervisor active (pid {0}) at {1}. Press Ctrl+C to stop." -f `
                        $sharedLlamaServerInstance.processId, $sharedLlamaServerInstance.baseUrl)
                }
            }
            Start-Sleep -Seconds 5
        }
    } finally {
        if ($null -ne $sharedLlamaServerInstance) {
            $null = Stop-SharedLlamaServer -Server $sharedLlamaServerInstance
        }
        foreach ($sessionDirectory in @($script:MotionServiceSessionLeases.Keys)) {
            $null = Release-MotionServiceSessionLease -SessionDirectory $sessionDirectory
        }
    }
    return
}

New-Item -ItemType Directory -Force -Path $WorkspaceRoot | Out-Null
# Resolve-Path alone preserves junction aliases. Use the same physical
# workspace as Python for the lease, child processes and persisted receipts.
$workspacePath = (Resolve-Path -LiteralPath $WorkspaceRoot).Path
$resolvedWorkspaceRoot = & $PythonCommand -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve(strict=True))' $workspacePath
if ($LASTEXITCODE -ne 0 -or -not ($resolvedWorkspaceRoot -is [string]) -or
    -not (Test-Path -LiteralPath $resolvedWorkspaceRoot -PathType Container)) {
    throw "Cannot resolve physical motion workspace: $workspacePath"
}
$env:EXERCISE_MOTION_RECONSTRUCTION_CACHE_DIR = Join-Path $resolvedWorkspaceRoot "reconstruction-cache"
$script:MotionWorkspaceLease = Acquire-MotionWorkspaceLease -WorkspaceRoot $resolvedWorkspaceRoot
try {
$movementRunStartedAtUtc = (Get-Date).ToUniversalTime().ToString("o")
$script:MotionRunOutcome = "running"
$summaryPath = Join-Path $resolvedWorkspaceRoot "workout_motion_generation_summary.json"
$earlyRunTargetCount = [int]$selectedDefinitionExerciseCount
$exerciseListPath = Join-Path $resolvedWorkspaceRoot "workout_plan_exercises.json"
$definitionReadinessReportPath = Join-Path $resolvedWorkspaceRoot "definition_readiness_report.json"
$definitionEffectivePlanPath = Join-Path $resolvedWorkspaceRoot "effective_workout_plan.json"
if ($SourceReferenceMappingJson) {
    $persistedMappingPath = Join-Path $resolvedWorkspaceRoot "source_reference_mapping.json"
    if (Test-Path -LiteralPath $persistedMappingPath) {
        if ((Get-FileHash -LiteralPath $persistedMappingPath).Hash -ne (Get-FileHash -LiteralPath $SourceReferenceMappingJson).Hash) {
            throw "Workspace source-reference approval mapping differs from this invocation. Use a new workspace."
        }
    } else {
        Copy-Item -LiteralPath $SourceReferenceMappingJson -Destination $persistedMappingPath
    }
    $SourceReferenceMappingJson = $persistedMappingPath
    $sourceReferenceBuilderArguments.SourceReferenceMappingJson = $persistedMappingPath
    $SourceReferenceMappingJson = $persistedMappingPath
    $sourceReferenceBuilderArguments.SourceReferenceMappingJson = $persistedMappingPath
}
Copy-Item -LiteralPath $definitionPreflightListPath -Destination $exerciseListPath -Force
Copy-Item -LiteralPath $definitionPreflightEffectivePlanPath -Destination $definitionEffectivePlanPath -Force
$definitionReadinessReport | Add-Member -NotePropertyName effectivePlanPath -NotePropertyValue $definitionEffectivePlanPath -Force
$definitionReadinessReport | Add-Member -NotePropertyName effectivePlanSha256 -NotePropertyValue (Get-FileHash -LiteralPath $definitionEffectivePlanPath -Algorithm SHA256).Hash -Force
$definitionReadinessReport | ConvertTo-Json -Depth 32 | Set-Content -LiteralPath $definitionReadinessReportPath -Encoding UTF8
$definitionPreflightReportPersisted = $true
$workoutPlanInputSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $resolvedWorkoutPlanJson).Hash
$effectiveWorkoutPlanInputSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $definitionEffectivePlanPath).Hash
$equipmentInputSha256 = if ([string]::IsNullOrWhiteSpace($EquipmentJson)) { "none" } else { (Get-FileHash -Algorithm SHA256 -LiteralPath $EquipmentJson).Hash }
$definitionsInputSha256 = if ($resolvedApprovedExerciseDefinitionsJson) { (Get-FileHash -Algorithm SHA256 -LiteralPath $resolvedApprovedExerciseDefinitionsJson).Hash } else { "none" }
$computedInputIdentityBytes = [System.Text.Encoding]::UTF8.GetBytes("$workoutPlanInputSha256`n$definitionsInputSha256`n$effectiveWorkoutPlanInputSha256`n$equipmentInputSha256")
if ($SourceReferenceMappingJson) {
    $mappingSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $SourceReferenceMappingJson).Hash
    $computedInputIdentityBytes = [System.Text.Encoding]::UTF8.GetBytes([System.Text.Encoding]::UTF8.GetString($computedInputIdentityBytes) + "`n$mappingSha256")
}
$computedInputIdentitySha256 = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($computedInputIdentityBytes))
$inputIdentitySha256 = if ([string]::IsNullOrWhiteSpace($InputIdentitySha256)) { $computedInputIdentitySha256 } else { $InputIdentitySha256 }
$progressCheckpointPath = Join-Path $resolvedWorkspaceRoot "workout_motion_generation_checkpoint.json"
$script:StagedWaveServiceQueueRoot = Join-Path (Join-Path $resolvedWorkspaceRoot "staged-wave-services") "v1"
$script:MotionServiceSessionLeases = @{}
$sharedLlamaServerInstance = $null
$warmGvhmrWorkerInstance = $null
$script:MotionSourceIdentityPath = Join-Path $resolvedWorkspaceRoot "motion_source_identity.json"
# Capture pre-existing state before the initial summary write below. That write
# creates a summary for a new workspace, which must not be mistaken for a prior
# run and used to disable valid completed-bake resume.
$priorRunStateExists = (
    (Test-Path -LiteralPath $progressCheckpointPath) -or
    (Test-Path -LiteralPath $summaryPath) -or
    (Test-Path -LiteralPath $script:MotionSourceIdentityPath)
)

function Write-EarlyMotionRunOutcomeSummary {
    param([string]$Outcome)

    $existingSummary = $null
    if (Test-Path -LiteralPath $summaryPath) {
        try { $existingSummary = Get-Content -LiteralPath $summaryPath -Raw | ConvertFrom-Json -ErrorAction Stop } catch {}
    }
    if ((Test-Path -LiteralPath $summaryPath) -and (
        -not $existingSummary -or
        $existingSummary.runId -ne $movementRunId -or
        $existingSummary.inputIdentitySha256 -ne $inputIdentitySha256
    )) {
        $oldSummaryHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $summaryPath).Hash.Substring(0, 12)
        $archiveStamp = (Get-Item -LiteralPath $summaryPath).LastWriteTimeUtc.ToString("yyyyMMddTHHmmssZ")
        $archivePath = "{0}.previous-{1}-{2}.json" -f $summaryPath, $archiveStamp, $oldSummaryHash
        $archiveIndex = 1
        while (Test-Path -LiteralPath $archivePath) {
            $archivePath = "{0}.previous-{1}-{2}-{3}.json" -f $summaryPath, $archiveStamp, $oldSummaryHash, $archiveIndex
            $archiveIndex += 1
        }
        Copy-Item -LiteralPath $summaryPath -Destination $archivePath
    }
    $nowUtc = (Get-Date).ToUniversalTime().ToString("o")
    $summary = [ordered]@{
        schemaVersion = 2
        runId = $movementRunId
        libraryRunId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $null } else { $LibraryRunId }
        outcome = $Outcome
        startedAtUtc = $movementRunStartedAtUtc
        completedAtUtc = if ($Outcome -eq "completed") { $nowUtc } else { $null }
        stoppedAtUtc = if ($Outcome -eq "stopped") { $nowUtc } else { $null }
        failedAtUtc = if ($Outcome -eq "failed") { $nowUtc } else { $null }
        generatedAt = $nowUtc
        inputIdentitySha256 = $inputIdentitySha256
        approvedDefinitionsSha256 = $definitionsInputSha256
        effectiveDefinitionPlanSha256 = $effectiveWorkoutPlanInputSha256
        motionSourceIdentity = $script:MotionSourceIdentity
        sourceWorkoutPlanPath = $resolvedWorkoutPlanJson
        sourceReferenceMappingPath = $persistedMappingPath
        sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
        workspaceRoot = $resolvedWorkspaceRoot
        totalExerciseCount = $earlyRunTargetCount
        terminalExerciseCount = 0
        successfulExerciseCount = 0
        unsuccessfulExerciseCount = 0
        pendingExerciseCount = $earlyRunTargetCount
        exercises = @()
    }
    $temporaryPath = "$summaryPath.$movementRunId.early.tmp"
    $summary | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryPath -Encoding UTF8
    Move-Item -Force -LiteralPath $temporaryPath -Destination $summaryPath
}

Write-EarlyMotionRunOutcomeSummary -Outcome "running"
$script:SchedulerTimelinePath = Join-Path $resolvedWorkspaceRoot "scheduler_timeline.json"
$priorSourceIdentity = $null
if (Test-Path -LiteralPath $script:MotionSourceIdentityPath) {
    try {
        $priorSourceIdentityEnvelope = Get-Content -LiteralPath $script:MotionSourceIdentityPath -Raw | ConvertFrom-Json
        if ($null -ne $priorSourceIdentityEnvelope.identity) {
            $priorSourceIdentity = $priorSourceIdentityEnvelope.identity
        } else {
            $priorSourceIdentity = $priorSourceIdentityEnvelope
        }
    } catch {
        $priorSourceIdentity = $null
    }
}
$script:MotionSourceIdentityMatchesPriorRun = $false
if ($null -ne $priorSourceIdentity) {
    $script:MotionSourceIdentityMatchesPriorRun = (
        [int]$priorSourceIdentity.schemaVersion -eq [int]$script:MotionSourceIdentity.schemaVersion -and
        "$($priorSourceIdentity.gitCommit)" -eq "$($script:MotionSourceIdentity.gitCommit)" -and
        "$($priorSourceIdentity.gitStatusSha256)" -eq "$($script:MotionSourceIdentity.gitStatusSha256)" -and
        "$($priorSourceIdentity.gitTrackedDiffSha256)" -eq "$($script:MotionSourceIdentity.gitTrackedDiffSha256)" -and
        "$($priorSourceIdentity.gitUntrackedContentSha256)" -eq "$($script:MotionSourceIdentity.gitUntrackedContentSha256)" -and
        "$($priorSourceIdentity.gitSubmoduleWorktreeSha256)" -eq "$($script:MotionSourceIdentity.gitSubmoduleWorktreeSha256)"
    )
}
$priorCheckpointPath = Join-Path $resolvedWorkspaceRoot "workout_motion_generation_checkpoint.json"
$priorSummaryPath = Join-Path $resolvedWorkspaceRoot "workout_motion_generation_summary.json"
if ($priorRunStateExists -and -not $script:MotionSourceIdentityMatchesPriorRun) {
    $DisableMotionProcessingResume = $true
    Write-Warning "Motion source identity changed; rechecking motion processing while retaining discovery and downloads with valid stage signatures."
}
$identityPayload = [ordered]@{
    capturedAt = (Get-Date).ToUniversalTime().ToString("o")
    identity = $script:MotionSourceIdentity
}
$identityTemporaryPath = "$($script:MotionSourceIdentityPath).tmp"
$identityPayload | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $identityTemporaryPath -Encoding UTF8
Move-Item -Force -LiteralPath $identityTemporaryPath -Destination $script:MotionSourceIdentityPath
$preparedCandidatesBySlug = @{}
if (-not [string]::IsNullOrWhiteSpace($PreparedCandidatesManifest)) {
    $preparedCandidatesBySlug = Import-PreparedCandidatesManifest -ManifestPath (Resolve-StrictPath $PreparedCandidatesManifest)
    Write-Host ("Prepared candidates manifest: {0} exercise(s) with fixed sources; discovery is bypassed for them." -f $preparedCandidatesBySlug.Count)
}
$resolvedSourceOutcomeIndexJson = if ([System.IO.Path]::IsPathRooted($SourceOutcomeIndexJson)) {
    [System.IO.Path]::GetFullPath($SourceOutcomeIndexJson)
} else {
    [System.IO.Path]::GetFullPath((Join-Path $repoRoot $SourceOutcomeIndexJson))
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $resolvedSourceOutcomeIndexJson) | Out-Null
# The persistent RECONSTRUCTION worker imports RECONSTRUCTION's demo/network directly, and the
# persistent GVHMR worker keeps preprocessing and prediction models resident.
$effectiveWarmGvhmrWorker = (
    $hasSelectedReadyDefinitionTargets -and
    ($WarmGvhmrWorker -or $GvhmrStageSplit -or
        ($parallelFeatures -and -not $PSBoundParameters.ContainsKey('WarmGvhmrWorker'))) -and
    -not $SkipWarmGvhmrWorker -and
    -not $RequireReconstructionCache
)
$effectiveGvhmrStageSplit = [bool]$GvhmrStageSplit
$resolvedGvhmrWorkerSessionDir = $null
$gvhmrWarmWorkerScriptPath = Join-Path $repoRoot "exercise_motion_pkg/gvhmr_warm_worker.py"
if ($effectiveWarmGvhmrWorker) {
    if (-not (Test-Path -LiteralPath $gvhmrWarmWorkerScriptPath)) {
        throw "Warm GVHMR worker script not found: $gvhmrWarmWorkerScriptPath"
    }
    $activeGvhmrWorkerSessionDir = if ([string]::IsNullOrWhiteSpace($GvhmrWorkerSessionDir)) {
        Join-Path $resolvedWorkspaceRoot "gvhmr-warm-worker"
    } else {
        $GvhmrWorkerSessionDir
    }
    New-Item -ItemType Directory -Force -Path $activeGvhmrWorkerSessionDir | Out-Null
    $resolvedGvhmrWorkerSessionDir = (Resolve-Path -LiteralPath $activeGvhmrWorkerSessionDir).Path
    # Claim and verify the previous service owner before publishing work to children.
    $null = Acquire-MotionServiceSessionLease `
        -SessionDirectory $resolvedGvhmrWorkerSessionDir `
        -Stage "GVHMR warm-worker service"
    foreach ($marker in @("ready.json", "heartbeat.json", "start_requested.json")) {
        Remove-Item -LiteralPath (Join-Path $resolvedGvhmrWorkerSessionDir $marker) -Force -ErrorAction SilentlyContinue
    }
    @{ status = "stopped"; stoppedByPid = $PID } | ConvertTo-Json |
        Set-Content -LiteralPath (Join-Path $resolvedGvhmrWorkerSessionDir "stopped.json") -Encoding UTF8
}
# Shared llama.cpp server (SHARED_LLAMA_SERVER.md): one supervisor-owned
# vision server for waves, discovery, and contract prefetch. Wave processes
# join the quiesce protocol through the session dir; discovery attaches by
# health-poll (an in-flight discovery request killed by a quiesce self-heals
# through the client recovery path - publishing discovery counters is a
# follow-up). Disabled entirely when vision ranking is off.
$effectiveSharedLlamaServer = (
    $hasSelectedReadySourceReviewTargets -and
    $SharedLlamaServer -and
    -not $SkipVisionRanking
)
$separateDiscoveryVision = $null -ne $DiscoveryImageMinTokens -and $DiscoveryImageMinTokens -ne $LlamaCppImageMinTokens
if ($separateDiscoveryVision -and $effectiveSharedLlamaServer) {
    throw "A discovery-only image budget requires an unshared llama.cpp server."
}
if ($separateDiscoveryVision -and $null -ne $LlamaCppImageMaxTokens -and $DiscoveryImageMinTokens -gt $LlamaCppImageMaxTokens) {
    throw "DiscoveryImageMinTokens cannot exceed LlamaCppImageMaxTokens."
}
if ($AttachExistingSharedLlamaServer -and -not $SharedLlamaServer) {
    throw "-AttachExistingSharedLlamaServer requires -SharedLlamaServer."
}
if ($AttachExistingSharedLlamaServer -and -not $effectiveSharedLlamaServer) {
    throw "-AttachExistingSharedLlamaServer requires an effective shared vision-server workload."
}
if ($effectiveGvhmrStageSplit) {
    if (-not $effectiveWarmGvhmrWorker) {
        throw "-GvhmrStageSplit requires the warm GVHMR worker and cannot be combined with -SkipWarmGvhmrWorker or -RequireReconstructionCache."
    }
    if (-not $effectiveSharedLlamaServer -or -not $verifiedExclusiveGpuSplit -or -not $globalGpuLockEnabled) {
        throw "-GvhmrStageSplit requires -SharedLlamaServer, the enabled shared GPU lock, and verified distinct primary/secondary GPU placement."
    }
}
$sharedLlamaServerInstance = $null
$sharedLlamaServerRestartRequired = $false
# Overlapping staged waves need that shared server: two concurrent wave VLM
# phases each spawn a dedicated llama-server without it, which cannot
# co-reside on the GPU. Collapse the cap to 1 (serialized waves, today's
# behavior) when it is unavailable.
$effectiveMaxConcurrentStagedWaves = if ($MaxConcurrentStagedWaves -gt 1 -and -not $effectiveSharedLlamaServer) {
    Write-Warning "MaxConcurrentStagedWaves > 1 requires -SharedLlamaServer; staged waves stay serialized for this run."
    1
} else {
    [int]$MaxConcurrentStagedWaves
}
if ($stagedWavesEnabled -and $effectiveMaxConcurrentStagedWaves -gt 2) {
    Write-Warning "The persistent staged-wave service supports two active waves; MaxConcurrentStagedWaves is reduced to 2 for this run."
    $effectiveMaxConcurrentStagedWaves = 2
}
# Separate devices and a shared server allow independent item requests.
# Explicit caps remain totals, and single-device requests keep exclusive admission.
$continuousItems = $effectiveMaxConcurrentStagedWaves -gt 1 -and $effectiveSharedLlamaServer -and
    $verifiedExclusiveGpuSplit -and $globalGpuLockEnabled -and -not $effectiveGvhmrStageSplit
$stagedRequestLimit = $effectiveMaxConcurrentStagedWaves
$stagedDownstreamLimit = 0
if ($continuousItems -and -not $PSBoundParameters.ContainsKey('MaxConcurrentStagedWaves')) {
    # Bound both the source window and the additional downstream backlog.
    $stagedRequestLimit = [Math]::Max(2, [Math]::Min(6, [Math]::Min($StagedWaveSize, $llamaParallelSlots + 2)))
    $stagedDownstreamLimit = $stagedRequestLimit
}
$readyQueueLimit = if ($stagedWavesEnabled) { $stagedRequestLimit } else { [Math]::Max($SourceDownloadWorkers, $resolvedBakeWorkers) }
$completionWorkerLimit = if ($continuousItems -and $null -eq $BakeWorkers) { 2 } else { $resolvedBakeWorkers }
$resolvedSharedLlamaServerSessionDir = $null
if ($effectiveSharedLlamaServer) {
    $activeSharedLlamaSessionDir = if ([string]::IsNullOrWhiteSpace($SharedLlamaServerSessionDir)) {
        Join-Path $resolvedWorkspaceRoot "shared-llama-server"
    } else {
        $SharedLlamaServerSessionDir
    }
    $resolvedSharedLlamaServerSessionDir = Resolve-SharedLlamaSessionDirectory `
        -Path $activeSharedLlamaSessionDir `
        -AttachExisting:$AttachExistingSharedLlamaServer
    # Every child process (waves, discovery jobs, contract prefetch) must
    # resolve the same session dir for the quiesce protocol to coordinate.
    $env:EXERCISE_MOTION_SHARED_LLAMA_SESSION_DIR = $resolvedSharedLlamaServerSessionDir
    # Start eagerly: contract prefetch runs BEFORE the drain loop and attaches
    # to this server; a lazy first start inside the loop would leave the
    # prefetch waiting on a server nobody has started yet. The drain loop's
    # health-check/lazy-restart logic then maintains this instance.
    if ($AttachExistingSharedLlamaServer) {
        if (Test-SharedLlamaExclusiveHandoffActive -SessionDir $resolvedSharedLlamaServerSessionDir) {
            throw "Cannot attach to shared llama.cpp session during an exclusive GPU handoff: $resolvedSharedLlamaServerSessionDir"
        }
        $attachedSharedLlamaOwner = Assert-ExistingSharedLlamaServer `
            -SessionDir $resolvedSharedLlamaServerSessionDir `
            -BaseUrl $LlamaCppBaseUrl `
            -Model $LlamaCppModel `
            -Parallel ([int]$LlamaCppParallel) `
            -ContextSize $LlamaCppCtxSize `
            -BatchSize $LlamaCppBatchSize `
            -UBatchSize $LlamaCppUBatchSize
        Write-Host ("Attached to externally supervised shared llama.cpp server (owner pid {0}, server pid {1}) at {2}." -f `
            $attachedSharedLlamaOwner.supervisorPid, $attachedSharedLlamaOwner.serverPid, $attachedSharedLlamaOwner.baseUrl)
    } else {
        $sharedLlamaServerInstance = Start-SharedLlamaServer -SessionDir $resolvedSharedLlamaServerSessionDir
    }
}
$sharedPreviewCachePath = if ([string]::IsNullOrWhiteSpace($YouTubePreviewCacheDir)) {
    Join-Path (Join-Path $repoRoot "build/exercise_motion") "youtube-preview-cache"
} else {
    $YouTubePreviewCacheDir
}
New-Item -ItemType Directory -Force -Path $sharedPreviewCachePath | Out-Null
$sharedSourceCachePath = if ([string]::IsNullOrWhiteSpace($YouTubeSourceCacheDir)) {
    Join-Path (Join-Path $repoRoot "build/exercise_motion") "youtube-source-cache"
} else {
    $YouTubeSourceCacheDir
}
New-Item -ItemType Directory -Force -Path $sharedSourceCachePath | Out-Null
$exerciseMotionContractCachePath = Join-Path $resolvedWorkspaceRoot "exercise-motion-contract-cache"
New-Item -ItemType Directory -Force -Path $exerciseMotionContractCachePath | Out-Null
$preflightArtifactPaths = @($definitionPreflightListPath, $definitionPreflightEffectivePlanPath, $definitionPreflightReportPath)
if ($SourceReferenceMappingJson) {
    $preflightArtifactPaths += @(
        (Join-Path $definitionPreflightDirectory 'source_reference_mapping.json'),
        (Join-Path $definitionPreflightDirectory 'source_reference_generation_plan.json')
    )
}
foreach ($preflightArtifactPath in $preflightArtifactPaths) {
    Remove-Item -LiteralPath $preflightArtifactPath -Force -ErrorAction SilentlyContinue
}
if (@(Get-ChildItem -LiteralPath $definitionPreflightDirectory -Force).Count -eq 0) {
    Remove-Item -LiteralPath $definitionPreflightDirectory -Force -ErrorAction SilentlyContinue
}
$youtubeBaseArgs = @(
    "-m", "exercise_motion_pkg.cli",
    "find-youtube-videos",
    "--results-per-query", "$ResultsPerQuery",
    "--youtube-search-timeout-seconds", "$YouTubeSearchTimeoutSeconds",
    "--max-candidates", "$MaxCandidates",
    "--candidate-review-batch-size", "$CandidateReviewBatchSize",
    "--candidate-review-target-suitable-count", "$CandidateReviewTargetSuitableCount",
    "--vision-candidates-per-exercise", "$VisionCandidatesPerExercise",
    "--vision-download-workers", "$VisionDownloadWorkers",
    "--exercise-motion-contract-cache-dir", $exerciseMotionContractCachePath,
    "--llama-cpp-base-url", $LlamaCppBaseUrl,
    "--llama-cpp-backend", $LlamaCppBackend,
    "--llama-cpp-temperature", "$LlamaCppTemperature",
    "--llama-cpp-server-startup-timeout-seconds", "$LlamaCppServerStartupTimeoutSeconds",
    "--llama-cpp-request-timeout-seconds", "$LlamaCppRequestTimeoutSeconds"
)
if ($null -ne $LlamaCppTopP) {
    $youtubeBaseArgs += @("--llama-cpp-top-p", "$LlamaCppTopP")
}
if ($null -ne $LlamaCppTopK) {
    $youtubeBaseArgs += @("--llama-cpp-top-k", "$LlamaCppTopK")
}
if (-not [string]::IsNullOrWhiteSpace($LlamaCppModel)) {
    $youtubeBaseArgs += @("--llama-cpp-model", $LlamaCppModel)
}
if (-not [string]::IsNullOrWhiteSpace($LlamaCppServerCommand)) {
    $youtubeBaseArgs += @("--llama-cpp-server-command", $LlamaCppServerCommand)
}
if (-not [string]::IsNullOrWhiteSpace($LlamaCppMmproj)) {
    $youtubeBaseArgs += @("--llama-cpp-mmproj", $LlamaCppMmproj)
}
$youtubeBaseArgs = Add-LlamaCppTextArgs -Arguments $youtubeBaseArgs
if ($VisionMaxChunksPerCandidate -gt 0) {
    $youtubeBaseArgs += @("--vision-max-chunks-per-candidate", "$VisionMaxChunksPerCandidate")
}
if ($NoExerciseNameRewrite) {
    $youtubeBaseArgs += "--no-exercise-name-rewrite"
}
if ($NoExerciseMotionContract) {
    $youtubeBaseArgs += "--no-exercise-motion-contract"
}
if (-not $SkipVisionRanking) {
    $youtubeBaseArgs += "--rank-with-vision"
}
if ($SemanticGateWithLlamaCpp -or -not $SkipSemanticGate) {
    $youtubeBaseArgs += @(
        "--semantic-gate-with-llama-cpp",
        "--semantic-gate-min-score", "$SemanticGateMinScore"
    )
    if ($null -ne $SemanticGateCandidatesPerExercise) {
        $youtubeBaseArgs += @("--semantic-gate-candidates-per-exercise", "$SemanticGateCandidatesPerExercise")
    }
    if ($null -ne $SemanticGateMaxCandidatesPerExercise) {
        $youtubeBaseArgs += @("--semantic-gate-max-candidates-per-exercise", "$SemanticGateMaxCandidatesPerExercise")
    }
    if ($null -ne $SemanticGateLlmWorkers) {
        $youtubeBaseArgs += @("--semantic-gate-llm-workers", "$SemanticGateLlmWorkers")
    }
}
if ($UseDeepSeekQueryPlanner) {
    $youtubeBaseArgs += @(
        "--use-deepseek-query-planner",
        "--deepseek-base-url", $DeepSeekBaseUrl,
        "--deepseek-model", $DeepSeekModel,
        "--deepseek-max-queries", "$DeepSeekMaxQueries"
    )
    if (-not [string]::IsNullOrWhiteSpace($DeepSeekApiKey)) {
        $youtubeBaseArgs += @("--deepseek-api-key", $DeepSeekApiKey)
    }
}
if ($UseLlamaCppQueryPlanner -and -not $SkipLlamaCppQueryPlanner -and -not $UseDeepSeekQueryPlanner) {
    $youtubeBaseArgs += "--use-llama-cpp-query-planner"
}
if ($null -ne $LlamaCppParallel) {
    $youtubeBaseArgs += @("--llama-cpp-parallel", "$LlamaCppParallel")
}
$discoveryTokenFloor = if ($separateDiscoveryVision) { $DiscoveryImageMinTokens } else { $LlamaCppImageMinTokens }
$youtubeBaseArgs = Add-LlamaCppTuningArgs -Arguments $youtubeBaseArgs -ImageMinTokens $discoveryTokenFloor
if ($effectiveSharedLlamaServer) {
    # Discovery and contract prefetch attach to the supervisor-owned shared
    # server; the session dir arrives via the inherited environment variable.
    $youtubeBaseArgs += "--llama-cpp-shared-server"
}
if ($null -ne $LlamaCppReasoningBudget) {
    $youtubeBaseArgs += @("--llama-cpp-reasoning-budget", "$LlamaCppReasoningBudget")
}
if (-not [string]::IsNullOrWhiteSpace($LlamaCppReasoningBudgetMessage)) {
    $youtubeBaseArgs += @("--llama-cpp-reasoning-budget-message", $LlamaCppReasoningBudgetMessage)
}
# Never leave a discovery-only server for the full-resolution bake to inherit.
if ($KeepLlamaCppServer -and -not $separateDiscoveryVision) {
    $youtubeBaseArgs += "--keep-llama-cpp-server"
}
if ($VisionFramesPerCandidate -gt 0) {
    $youtubeBaseArgs += @("--vision-frames-per-candidate", "$VisionFramesPerCandidate")
}
if ($PosePrefilter -or -not $SkipPosePrefilter) {
    $youtubeBaseArgs += @(
        "--pose-prefilter",
        "--pose-prefilter-model", $PosePrefilterModel,
        "--pose-prefilter-sample-fps", "$PosePrefilterSampleFps",
        "--pose-prefilter-max-seconds", "$PosePrefilterMaxSeconds",
        "--pose-prefilter-scan-strategy", $PosePrefilterScanStrategy,
        "--pose-prefilter-window-seconds", "$PosePrefilterWindowSeconds",
        "--pose-prefilter-overlap-seconds", "$PosePrefilterOverlapSeconds",
        "--pose-prefilter-min-score", "$PosePrefilterMinScore",
        "--pose-prefilter-workers", "$PosePrefilterWorkers",
        "--pose-prefilter-device", $PosePrefilterDevice,
        "--pose-prefilter-batch-size", "$PosePrefilterBatchSize"
    )
    if ($null -ne $PosePrefilterCandidatesPerExercise) {
        $youtubeBaseArgs += @("--pose-prefilter-candidates-per-exercise", "$PosePrefilterCandidatesPerExercise")
    }
}

$workItems = @()
$usedSlugs = @{}
$exerciseIndex = 0
foreach ($exercise in $exerciseList.exercises) {
    Exit-IfMotionRunInterrupted
    $exerciseName = [string]($exercise.exerciseName ?? $exercise.name ?? $exercise.id ?? "exercise")
    $exerciseId = [string]($exercise.exerciseId ?? $exercise.id ?? (ConvertTo-Slug $exerciseName))
    $sourceExerciseName = [string]($exercise.sourceExerciseName ?? "")
    $equipmentQualifiedExerciseName = [string]($exercise.equipmentQualifiedExerciseName ?? "")
    $slugSource = [string]($exercise.slug ?? $exerciseId ?? $exerciseName)
    $exerciseSlug = ConvertTo-Slug $slugSource
    if ($usedSlugs.ContainsKey($exerciseSlug)) {
        $usedSlugs[$exerciseSlug] += 1
        $exerciseSlug = "$exerciseSlug-$($usedSlugs[$exerciseSlug])"
    } else {
        $usedSlugs[$exerciseSlug] = 1
    }
    if ($hasExerciseFilter) {
        $exerciseIdKey = $exerciseId.Trim().ToLowerInvariant()
        $exerciseNameKeys = @($exerciseName, $sourceExerciseName, $equipmentQualifiedExerciseName) |
            Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
            ForEach-Object { $_.Trim().ToLowerInvariant() }
        $exerciseSlugKeys = @($exerciseSlug)
        foreach ($slugAliasSource in @($sourceExerciseName, $equipmentQualifiedExerciseName)) {
            if (-not [string]::IsNullOrWhiteSpace($slugAliasSource)) {
                $exerciseSlugKeys += ConvertTo-Slug $slugAliasSource
            }
        }
        $exerciseSlugKeys = @($exerciseSlugKeys | Select-Object -Unique)
        $matchesExerciseName = $false
        foreach ($exerciseNameKey in @($exerciseNameKeys)) {
            if ($onlyExerciseNameSet.ContainsKey($exerciseNameKey)) {
                $matchesExerciseName = $true
                break
            }
        }
        $matchesExerciseSlug = $false
        foreach ($exerciseSlugKey in @($exerciseSlugKeys)) {
            if ($onlyExerciseSlugSet.ContainsKey($exerciseSlugKey)) {
                $matchesExerciseSlug = $true
                break
            }
        }
        if (
            -not $matchesExerciseSlug -and
            -not $onlyExerciseIdSet.ContainsKey($exerciseIdKey) -and
            -not $matchesExerciseName
        ) {
            continue
        }
    }
    $exerciseWorkspace = Join-Path $resolvedWorkspaceRoot $exerciseSlug
    $exercisePlanPath = Join-Path $exerciseWorkspace "exercise_plan.json"
    $exerciseCandidatesPath = Join-Path $exerciseWorkspace "youtube_candidates.json"
    $prefetchPath = Join-Path $exerciseWorkspace "youtube_candidate_prefetch.json"
    $exerciseDefinitionReadinessReportPath = Join-Path $exerciseWorkspace "definition_readiness_report.json"
    $sourceDownloadReportPath = Join-Path $exerciseWorkspace "youtube_source_prefetch.json"
    $fallbackSourceDownloadReportPath = Join-Path $exerciseWorkspace "youtube_source_fallback_prefetch.json"
    $primarySourceDownloadLogPath = Join-Path $exerciseWorkspace "source_download.primary.log"
    $fallbackSourceDownloadLogPath = Join-Path $exerciseWorkspace "source_download.fallback.log"
    $sourceCachePath = $sharedSourceCachePath
    $previewCachePath = $sharedPreviewCachePath
    $bakeWorkspace = Join-Path $exerciseWorkspace "bake"
    $logPath = Join-Path $exerciseWorkspace "bake.log"

    New-Item -ItemType Directory -Force -Path $exerciseWorkspace | Out-Null
    Initialize-ExerciseRunLog -Path $logPath -RunId $movementRunId
    New-OneExercisePlanJson -Exercise $exercise -OutPath $exercisePlanPath

    $discoveryArgs = @($youtubeBaseArgs)
    $discoveryArgs += @('--discovery-candidate-budget', "$DiscoveryCandidateBudget",
        '--discovery-time-budget-seconds', "$DiscoveryTimeBudgetSeconds")
    $discoveryArgs += @(
        "--workout-plan-json", $exercisePlanPath,
        "--definition-readiness-report-json", $exerciseDefinitionReadinessReportPath,
        "--out-json", $exerciseCandidatesPath,
        "--youtube-preview-cache-dir", $previewCachePath,
        "--source-outcome-index", $resolvedSourceOutcomeIndexJson
    )
    $exerciseExcludeCandidateJsonPaths = @($resolvedExcludeYoutubeCandidatesJson)
    $exerciseExcludeCandidateJsonPaths += Get-PreviousCandidateJsonPaths `
        -WorkspaceRoots $resolvedExcludeCandidatesFromWorkspaceRoot `
        -ExerciseSlug $exerciseSlug `
        -PreservePath $(if ($preparedCandidatesBySlug.ContainsKey($exerciseSlug)) { $exerciseCandidatesPath } else { $null })
    foreach ($excludeCandidatesJsonPath in @($exerciseExcludeCandidateJsonPaths | Select-Object -Unique)) {
        $discoveryArgs += @("--exclude-youtube-candidates-json", $excludeCandidatesJsonPath)
    }
    foreach ($excludeVideoId in @($ExcludeYoutubeVideoId)) {
        if (-not [string]::IsNullOrWhiteSpace($excludeVideoId)) {
            $discoveryArgs += @("--exclude-youtube-video-id", $excludeVideoId)
        }
    }
    foreach ($excludeUrl in @($ExcludeYoutubeUrl)) {
        if (-not [string]::IsNullOrWhiteSpace($excludeUrl)) {
            $discoveryArgs += @("--exclude-youtube-url", $excludeUrl)
        }
    }
    $prefetchArgs = Set-CommandArgumentValue -Arguments $discoveryArgs -Name "--out-json" -Value $prefetchPath
    $prefetchArgs = [string[]](@($prefetchArgs) + "--prefetch-only")
    $exercisePlanSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $exercisePlanPath).Hash.ToLowerInvariant()
    $equipmentSha256 = if (-not [string]::IsNullOrWhiteSpace($EquipmentJson)) {
        (Get-FileHash -Algorithm SHA256 -LiteralPath $EquipmentJson).Hash.ToLowerInvariant()
    } else {
        ""
    }
    $prefetchArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $prefetchArgs
    $discoveryArgs = [string[]](@($discoveryArgs) + @("--prefetched-candidates-json", $prefetchPath))
    $primarySourceDownloadArgs = @(
        "-m", "exercise_motion_pkg.cli",
        "prefetch-youtube-sources",
        "--candidates-json", $exerciseCandidatesPath,
        "--youtube-source-cache-dir", $sourceCachePath,
        "--max-candidates", "1",
        "--start-index", "0",
        "--workers", "1",
        "--out-json", $sourceDownloadReportPath
    )
    $fallbackSourceDownloadArgs = @(
        "-m", "exercise_motion_pkg.cli",
        "prefetch-youtube-sources",
        "--candidates-json", $exerciseCandidatesPath,
        "--youtube-source-cache-dir", $sourceCachePath,
        "--max-candidates", "$([Math]::Max(1, $SourceDownloadCandidates - 1))",
        "--start-index", "1",
        "--workers", "1",
        "--out-json", $fallbackSourceDownloadReportPath
    )
    $primarySourceDownloadArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $primarySourceDownloadArgs
    $fallbackSourceDownloadArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $fallbackSourceDownloadArgs

    $bakeArgs = @(
        "-m", "exercise_motion_pkg.cli",
        "bake-and-rank",
        "--candidates-json", $exerciseCandidatesPath,
        "--exercise-plan-json", $exercisePlanPath,
        # Shared contract cache with discovery/contract prefetch so staged
        # waves reuse generated contracts instead of regenerating them.
        "--exercise-motion-contract-cache-dir", $exerciseMotionContractCachePath,
        "--fallback-candidates", "$FallbackCandidates",
        "--max-source-window-attempts", "$MaxSourceWindowAttempts",
        "--max-final-output-rejections", "$MaxFinalOutputRejections",
        "--max-reconstruction-candidate-attempts", "$MaxReconstructionCandidateAttempts",
        "--source-review-timeout-seconds", "$SourceReviewTimeoutSeconds",
        "--final-review-timeout-seconds", "$FinalReviewTimeoutSeconds",
        "--candidate-timeout-seconds", "$CandidateTimeoutSeconds",
        "--exercise-timeout-seconds", "$ExerciseTimeoutSeconds",
        "--max-selected-results", "$MaxSelectedResults",
        "--candidate-workers", "$CandidateWorkers",
        "--youtube-source-cache-dir", $sourceCachePath,
        "--youtube-preview-cache-dir", $previewCachePath,
        "--source-outcome-index", $resolvedSourceOutcomeIndexJson,
        "--workspace", $bakeWorkspace,
        "--body-model-root", $resolvedBodyModelRoot,
        "--reconstruction-timeout-seconds", "$ReconstructionTimeoutSeconds",
        "--segment-confidence-threshold", "$SegmentConfidenceThreshold",
        "--segment-padding-seconds", "$SegmentPaddingSeconds",
        "--segment-end-padding-seconds", "$SegmentEndPaddingSeconds",
        "--segment-max-seconds", "$SegmentMaxSeconds",
        "--segment-classification-workers", "$SegmentClassificationWorkers",
        "--review-frames", "$ReviewFrames",
        "--review-llm-workers", "$ReviewLlmWorkers",
        "--max-review-windows", "$MaxReviewWindows",
        "--min-selected-score", "$MinSelectedScore",
        "--final-output-validation-min-score", "$FinalOutputValidationMinScore",
        "--llama-cpp-base-url", $LlamaCppBaseUrl,
        "--llama-cpp-backend", $LlamaCppBackend,
        "--llama-cpp-temperature", "$LlamaCppTemperature",
        "--llama-cpp-server-startup-timeout-seconds", "$LlamaCppServerStartupTimeoutSeconds",
        "--llama-cpp-request-timeout-seconds", "$LlamaCppRequestTimeoutSeconds",
        "--artifact-retention", $ArtifactRetention
    )
    if ($PSBoundParameters.ContainsKey('SegmentMinSeconds') -and $null -ne $SegmentMinSeconds) {
        $bakeArgs += @("--segment-min-seconds", "$SegmentMinSeconds")
    }
    if ($null -ne $LlamaCppTopP) {
        $bakeArgs += @("--llama-cpp-top-p", "$LlamaCppTopP")
    }
    if ($ComparativeSegmentSelection) {
        $bakeArgs += "--comparative-segment-selection"
    }
    if ($null -ne $LlamaCppTopK) {
        $bakeArgs += @("--llama-cpp-top-k", "$LlamaCppTopK")
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppModel)) {
        $bakeArgs += @("--llama-cpp-model", $LlamaCppModel)
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppServerCommand)) {
        $bakeArgs += @("--llama-cpp-server-command", $LlamaCppServerCommand)
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppMmproj)) {
        $bakeArgs += @("--llama-cpp-mmproj", $LlamaCppMmproj)
    }
    $bakeArgs = Add-LlamaCppTextArgs -Arguments $bakeArgs
    if ($null -ne $LlamaCppParallel) {
        $bakeArgs += @("--llama-cpp-parallel", "$LlamaCppParallel")
    }
    $bakeArgs = Add-LlamaCppTuningArgs -Arguments $bakeArgs
    if ($FastProfile) {
        # Single baseline bake + no final VLM; refinement keeps the
        # source-guided vertical trajectory repair. Deterministic gates intact.
        $SkipAdaptivePreviewSettings = $true
        $RankPreviewVariants = $false
        $FinalOutputValidation = $false
        $SkipFinalOutputValidation = $true
    }
    if ($null -ne $LlamaCppReasoningBudget) {
        $bakeArgs += @("--llama-cpp-reasoning-budget", "$LlamaCppReasoningBudget")
    }
    if (-not [string]::IsNullOrWhiteSpace($LlamaCppReasoningBudgetMessage)) {
        $bakeArgs += @("--llama-cpp-reasoning-budget-message", $LlamaCppReasoningBudgetMessage)
    }
    if ($FinalOutputValidation -and -not $SkipFinalOutputValidation) {
        $bakeArgs += "--final-output-validation"
    }
    if ($SkipFinalOutputValidation) {
        $bakeArgs += "--skip-final-output-validation"
    }
    if ($TwoScaleSourceValidation) {
        $bakeArgs += "--two-scale-source-validation"
    }
    if ($NoExerciseMotionContract) {
        $bakeArgs += "--no-exercise-motion-contract"
    }
    if ($RankPreviewVariants -and -not $SkipPreviewVariantRanking) {
        $bakeArgs += "--rank-preview-variants"
    }
    if ($AdaptivePreviewSettings -or (-not $SkipAdaptivePreviewSettings -and -not $RankPreviewVariants)) {
        $bakeArgs += @(
            "--adaptive-preview-settings",
            "--max-adaptive-preview-settings", "$MaxAdaptivePreviewSettings"
        )
    }
    if (-not $ClassifySupportDominance -or $SkipSupportDominanceClassification) {
        $bakeArgs += "--no-classify-support-dominance"
    }
    if ($null -ne $SegmentWindowSeconds) {
        $bakeArgs += @("--segment-window-seconds", "$SegmentWindowSeconds")
    }
    if ($null -ne $SegmentOverlapSeconds) {
        $bakeArgs += @("--segment-overlap-seconds", "$SegmentOverlapSeconds")
    }
    if ($null -ne $SegmentFramesPerWindow) {
        $bakeArgs += @("--segment-frames-per-window", "$SegmentFramesPerWindow")
    }
    $bakeArgs += @(
        "--use-reconstruction-docker",
        "--reconstruction-docker-image", $ReconstructionDockerImage,
        "--reconstruction-docker-gpus", $ReconstructionDockerGpus,
        "--reconstruction-docker-shm-size", $ReconstructionDockerShmSize
    )
    $bakeArgs += @("--motion-reconstructor", "gvhmr")
    if ($RequireReconstructionCache) {
        $bakeArgs += "--require-reconstruction-cache"
    }
    if ($FastProfile) {
        $bakeArgs += @("--structural-refinement-vertical-only")
    }
    if ($effectiveWarmGvhmrWorker) {
        $bakeArgs += @(
            "--warm-gvhmr-worker",
            "--gvhmr-worker-session-dir", $resolvedGvhmrWorkerSessionDir,
            "--gvhmr-worker-mount-root", $resolvedWorkspaceRoot,
            "--gvhmr-worker-timeout-seconds", "$GvhmrWorkerJobTimeoutSeconds"
        )
    }
    if ($effectiveGvhmrStageSplit) {
        $bakeArgs += "--gvhmr-stage-split"
    }
    if ($effectiveSharedLlamaServer) {
        $bakeArgs += @(
            "--shared-llama-server",
            "--shared-llama-server-session-dir", $resolvedSharedLlamaServerSessionDir
        )
    }
    if ($SkipMotionTuning) {
        $bakeArgs += "--skip-motion-tuning"
    }
    if (-not [string]::IsNullOrWhiteSpace($SegmentBaseUrl)) {
        $bakeArgs += @("--segment-base-url", $SegmentBaseUrl)
    }
    if (-not [string]::IsNullOrWhiteSpace($SegmentModel)) {
        $bakeArgs += @("--segment-model", $SegmentModel)
    }
    if ($SkipSourceSegmentDetection) {
        $bakeArgs += "--skip-source-segment-detection"
    }
    if (-not $SkipPreReconstructionSourceValidation) {
        $bakeArgs += "--pre-reconstruction-source-validation"
    }
    if ($SkipPreReconstructionSourceValidation) {
        $bakeArgs += "--skip-pre-reconstruction-source-validation"
    }
    $workItems += [pscustomobject]@{
        index = $exerciseIndex
        exerciseId = $exerciseId
        exerciseName = $exerciseName
        exerciseSlug = $exerciseSlug
        definitionReadinessReportPath = $exerciseDefinitionReadinessReportPath
        definitionReadinessStatus = if ($exercise.definitionReadiness.status -eq "ready") { "ready" } else { "needs_definition_review" }
        definitionReadinessReason = if ($exercise.definitionReadiness.reason) { [string]$exercise.definitionReadiness.reason } else { "readiness_missing" }
        sourceReviewBudgetReadiness = $exercise.sourceReviewBudgetReadiness
        sourceReviewBudgetReady = ($exercise.sourceReviewBudgetReadiness.ready -eq $true)
        candidateCount = $null
        exerciseWorkspace = $exerciseWorkspace
        exercisePlanPath = $exercisePlanPath
        exerciseCandidatesPath = $exerciseCandidatesPath
        prefetchPath = $prefetchPath
        prefetchArgumentsSha256 = $prefetchArgumentsSha256
        discoveryArgumentsSha256 = ""
        discoverySemanticArgumentsSha256 = ""
        exercisePlanSha256 = $exercisePlanSha256
        equipmentSha256 = $equipmentSha256
        sourceDownloadReportPath = $sourceDownloadReportPath
        fallbackSourceDownloadReportPath = $fallbackSourceDownloadReportPath
        primarySourceDownloadArgumentsSha256 = $primarySourceDownloadArgumentsSha256
        fallbackSourceDownloadArgumentsSha256 = $fallbackSourceDownloadArgumentsSha256
        primarySourceDownloadLogPath = $primarySourceDownloadLogPath
        fallbackSourceDownloadLogPath = $fallbackSourceDownloadLogPath
        hasFallbackSourceDownloads = $SourceDownloadCandidates -gt 1
        sourceCachePath = $sourceCachePath
        previewCachePath = $previewCachePath
        excludeCandidateJsonPaths = [string[]]($exerciseExcludeCandidateJsonPaths | Select-Object -Unique)
        bakeWorkspace = $bakeWorkspace
        logPath = $logPath
        candidateReviewTargetSuitableCount = $initialTargetSuitableCount
        maxCandidateReviewTargetSuitableCount = $resolvedMaxCandidateReviewTargetSuitableCount
        maxSelectedResults = $MaxSelectedResults
        maxCandidates = $MaxCandidates
        visionCandidatesPerExercise = $VisionCandidatesPerExercise
        discoverySeconds = 0.0
        prefetchSeconds = 0.0
        prefetchReused = $false
        discoveryReused = $false
        discoveryCandidatesReviewed = 0
        lastDiscoveryTurnReviewed = 0
        primarySourceDownloadReused = $false
        fallbackSourceDownloadReused = $false
        bakeReused = $false
        motionProcessingResumed = $false
        preparedCandidates = $false
        sourceDownloadSeconds = 0.0
        bakeCommandSeconds = 0.0
        discoveryAttemptCount = 0
        bakeAttemptCount = 0
        attempts = @()
        discoveryArgs = [string[]]$discoveryArgs
        prefetchArgs = [string[]]$prefetchArgs
        primarySourceDownloadArgs = [string[]]$primarySourceDownloadArgs
        fallbackSourceDownloadArgs = [string[]]$fallbackSourceDownloadArgs
        bakeArgs = [string[]]$bakeArgs
    }
    $exerciseIndex += 1
}

if ($workItems.Count -eq 0) {
    if ($hasExerciseFilter) {
        throw "No exercises matched the supplied OnlyExerciseSlug/OnlyExerciseId/OnlyExerciseName filters."
    }
    throw "No exercises were queued for movement generation."
}
# Discovery can wait on model I/O after releasing the cross-process YOLO
# lease. Divide the existing vision slots between two independent turns.
$splitDiscoveryTurns = $continuousItems -and $posePrefilterUsesGpu -and $null -eq $DiscoveryWorkers -and
    -not $visionLlmWorkersExplicit -and $llamaParallelSlots -ge 2 -and $workItems.Count -gt 1
if ($splitDiscoveryTurns) { $resolvedDiscoveryWorkers = 2 }
$activeDiscoveryWorkerBudget = [Math]::Max(1, [Math]::Min($resolvedDiscoveryWorkers, $workItems.Count))
$resolvedDiscoveryVisionLlmWorkers = if ($visionLlmWorkersExplicit) {
    [Math]::Max(1, [int]$VisionLlmWorkers)
} else {
    [Math]::Max(1, [int][Math]::Floor($llamaParallelSlots / $activeDiscoveryWorkerBudget))
}
if (-not $visionLlmWorkersExplicit) {
    $VisionLlmWorkers = $resolvedDiscoveryVisionLlmWorkers
}
foreach ($workItem in $workItems) {
    $workItem.discoveryArgs = [string[]](@($workItem.discoveryArgs) + @("--vision-llm-workers", "$resolvedDiscoveryVisionLlmWorkers"))
    $workItem.discoveryArgumentsSha256 = Get-ArgumentArraySha256 -Arguments $workItem.discoveryArgs
    $workItem.discoverySemanticArgumentsSha256 = Get-DiscoverySemanticArgumentArraySha256 -Arguments $workItem.discoveryArgs
}

Write-Host ("Inference: {0} parallel slots | batch {1} | microbatch {2} | total context {3}" -f $llamaParallelSlots, $LlamaCppBatchSize, $LlamaCppUBatchSize, $LlamaCppCtxSize)
$contractPrefetchSummary = [ordered]@{
    enabled = $false
    reportPath = $null
    elapsedSeconds = 0.0
    counts = $null
}
$contractPrefetchReport = $null
if ($NoExerciseMotionContract) {
    # SHA-256 of the canonical JSON identity `null`, matching Python's
    # source_contract_clearance_sha256(None).
    $nullContractSha256 = "74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c0198921a72e7"
    foreach ($workItem in $workItems) {
        $workItem | Add-Member -NotePropertyName currentContractSha256 -NotePropertyValue $nullContractSha256 -Force
    }
}
foreach ($workItem in $workItems) {
    if (-not $preparedCandidatesBySlug.ContainsKey($workItem.exerciseSlug)) { continue }
    $retainedSourceInterval = $preparedCandidatesBySlug[$workItem.exerciseSlug].retainedSourceInterval
    if ($null -eq $retainedSourceInterval) { continue }
    $workItem | Add-Member `
        -NotePropertyName retainedSourceContractReceiptSha256 `
        -NotePropertyValue ([string]$retainedSourceInterval.exerciseMotionContractSha256) `
        -Force
}
if (-not $NoExerciseMotionContract -and -not $SkipVisionRanking -and -not $SkipExerciseMotionContractPrefetch) {
    $contractPrefetchReportPath = Join-Path $resolvedWorkspaceRoot "exercise_motion_contract_prefetch_report.json"
    $retainedContractWorkItems = @()
    $newContractWorkItems = @()
    foreach ($workItem in $workItems) {
        if ($workItem.definitionReadinessStatus -ne "ready") { continue }
        if ($ReuseExistingSelected -and $null -ne (Get-SelectedOutputArtifacts -WorkItem $workItem)) {
            $retainedContractWorkItems += $workItem
        } elseif (-not $stagedWavesEnabled -and $workItem.sourceReviewBudgetReady) {
            # Staged discovery loads or creates its own contract on demand.
            # Only retained selections need binding evidence before admission.
            $newContractWorkItems += $workItem
        }
    }
    $contractPrefetchWorkItems = @(
        @($retainedContractWorkItems) + @($newContractWorkItems) |
            Group-Object { [string]$_.index } |
            ForEach-Object { $_.Group[0] }
    )
    if ($contractPrefetchWorkItems.Count -gt 0) {
        $contractPrefetchArgs = [string[]](@(
            $youtubeBaseArgs
            "--workout-plan-json", $definitionEffectivePlanPath,
            "--out-json", $contractPrefetchReportPath,
            "--contract-prefetch-only",
            "--contract-prefetch-workers", "$llamaParallelSlots"
        ))
        if (-not [string]::IsNullOrWhiteSpace($EquipmentJson)) {
            $contractPrefetchArgs = [string[]](@($contractPrefetchArgs) + @("--equipment-json", $EquipmentJson))
        }
        $contractReadinessReportPath = Join-Path $resolvedWorkspaceRoot "contract_prefetch_definition_readiness_report.json"
        $contractPrefetchArgs += @("--definition-readiness-report-json", $contractReadinessReportPath)
        foreach ($workItem in $contractPrefetchWorkItems) {
            $contractPrefetchArgs = [string[]](@($contractPrefetchArgs) + @("--only-exercise-id", $workItem.exerciseId))
        }
        Write-Host ("Preparing contracts for {0} retained selection(s) and the first {1} new exercise(s) before reuse." -f $retainedContractWorkItems.Count, $newContractWorkItems.Count)
        $contractPrefetchStarted = Get-Date
        Invoke-PythonModule -Arguments $contractPrefetchArgs
        $contractPrefetchReport = Get-Content -LiteralPath $contractPrefetchReportPath -Raw | ConvertFrom-ReconstructionJson
        foreach ($result in @($contractPrefetchReport.exercises)) {
            $matchingItem = $workItems | Where-Object { [string]$_.exerciseId -eq [string]$result.exerciseId } | Select-Object -First 1
            if ($matchingItem -and $result.status -in @("generated", "reused") -and
                -not [string]::IsNullOrWhiteSpace([string]$result.sourceSelectionContractSha256)) {
                $matchingItem | Add-Member -NotePropertyName currentContractSha256 -NotePropertyValue ([string]$result.sourceSelectionContractSha256) -Force
                $matchingItem | Add-Member -NotePropertyName currentContractCachePath -NotePropertyValue ([string]$result.cachePath) -Force
            }
        }
        Write-Host ("Contracts ready: {0} reused, {1} generated, {2} failed" -f $contractPrefetchReport.counts.reused, $contractPrefetchReport.counts.generated, $contractPrefetchReport.counts.failed)
        $contractPrefetchSummary = [ordered]@{
            enabled = $true
            reportPath = $contractPrefetchReportPath
            elapsedSeconds = [Math]::Round(((Get-Date) - $contractPrefetchStarted).TotalSeconds, 3)
            counts = $contractPrefetchReport.counts
        }
    }
}
$existingSelectedSummaryByIndex = @{}
$existingSelectedSummaryChecked = @{}
if ($ReuseExistingSelected) {
    $policyReauditSlugs = [string[]]@(
        $workItems |
            Where-Object { $_.definitionReadinessStatus -eq "ready" -and (Test-SelectionNeedsPolicyReaudit -WorkItem $_) } |
            ForEach-Object { "$($_.exerciseSlug)" }
    )
    if ($policyReauditSlugs.Count -gt 0) {
        Invoke-SelectionPolicyReaudit -ExerciseSlugs $policyReauditSlugs
    }
    foreach ($workItem in $workItems) {
        $indexKey = [string]$workItem.index
        Exit-IfMotionRunInterrupted
        $existingSelectedSummaryChecked[$indexKey] = $true
        $existingSummary = Get-ExistingSelectedSummary -WorkItem $workItem
        if ($existingSummary) {
            $existingSelectedSummaryByIndex[$indexKey] = $existingSummary
        }
    }
}
$summaryByIndex = @{}
$script:LastIncrementalMobilePackageSuccessfulCount = -1
$script:NextIncrementalMobilePackageAttemptAt = [datetime]::MinValue

$script:IncrementalPackageJob = $null
$script:RequestedPackageCount = -1
$script:PackageExportClosed = $false

function Receive-IncrementalMobilePackage {
    param([switch]$Drain)
    $job = $script:IncrementalPackageJob
    if (-not $job) { return }
    if ($Drain) {
        while ($job.State -in 'NotStarted', 'Running' -and -not (Test-MotionRunCancelRequested)) {
            Stop-ExpiredOutputJob -Job $job -TimeoutSeconds $OutputTimeoutSeconds
            Wait-Job -Job $job -Timeout 1 | Out-Null
        }
    }
    if (Test-MotionRunCancelRequested) { Stop-Job -Job $job }
    Stop-ExpiredOutputJob -Job $job -TimeoutSeconds $OutputTimeoutSeconds
    if ($job.State -in 'NotStarted', 'Running') { return }
    $script:IncrementalPackageJob = $null
    try {
        $result = Receive-Job -Job $job -ErrorAction Stop
        if (Test-MotionRunCancelRequested) { return }
        if (-not $result.confirmed) { throw "Package builder did not confirm export. $($result.error)" }
        $script:LastIncrementalMobilePackageSuccessfulCount = $result.count
        $script:NextIncrementalMobilePackageAttemptAt = [datetime]::MinValue
        Write-Host ("Mobile package updated: {0} approved movement(s) at {1}" -f $result.count, $result.path)
    } catch {
        $script:NextIncrementalMobilePackageAttemptAt = (Get-Date).AddSeconds(30)
        Write-Warning "Could not refresh the mobile import package. $($_.Exception.Message)"
    } finally {
        Remove-Job -Job $job -Force
    }
}

function Update-IncrementalMobilePackage {
    param([int]$SuccessfulCount, [switch]$Drain)
    if ($script:PackageExportClosed -or [string]::IsNullOrWhiteSpace($IncrementalMobilePackageOutputJson)) { return }
    $script:RequestedPackageCount = $SuccessfulCount
    Receive-IncrementalMobilePackage -Drain:$Drain
    # One writer owns the output. While busy, coalesce checkpoints to the latest count.
    if ($script:IncrementalPackageJob -or (Test-MotionRunCancelRequested) -or
        $SuccessfulCount -eq $script:LastIncrementalMobilePackageSuccessfulCount -or
        (Get-Date) -lt $script:NextIncrementalMobilePackageAttemptAt) { return }
    $script:IncrementalPackageJob = Start-ThreadJob -Name 'incremental-package' -ArgumentList @(
        (Join-Path $repoRoot 'scripts/build_workout_plan_movement_package.ps1'), $resolvedWorkoutPlanJson,
        $sourceReferenceBuilderArguments, $progressCheckpointPath,
        [System.IO.Path]::GetFullPath($IncrementalMobilePackageOutputJson), $SuccessfulCount
    ) -ScriptBlock {
        param($mobilePackageBuilder, $resolvedWorkoutPlanJson, $sourceReferenceBuilderArguments,
              $progressCheckpointPath, $resolvedIncrementalOutputJson, $count)
        $builderOutput = @(
            & pwsh -NoProfile -File $mobilePackageBuilder `
                -WorkoutPlanPackageJson $resolvedWorkoutPlanJson `
                @sourceReferenceBuilderArguments `
                -MotionSummaryJson $progressCheckpointPath `
                -OutputJson $resolvedIncrementalOutputJson `
                -StrictIdMatch `
                -AllowEmpty 2>&1
        )
        $confirmed = $LASTEXITCODE -eq 0 -and
            @($builderOutput | Where-Object { "$_" -like "wrote $resolvedIncrementalOutputJson with *" }).Count -gt 0 -and
            (Test-Path -LiteralPath $resolvedIncrementalOutputJson -PathType Leaf)
        [pscustomobject]@{ confirmed=$confirmed; count=$count; path=$resolvedIncrementalOutputJson; error=($builderOutput -join ' ') }
    }
    if ($Drain) { Receive-IncrementalMobilePackage -Drain }
}

function Write-JsonAtomically {
    param([string]$Path, [object]$Value, [int]$Depth = 64)
    $temporaryPath = "$Path.$movementRunId.tmp"
    $Value | ConvertTo-Json -Depth $Depth | Set-Content -LiteralPath $temporaryPath -Encoding UTF8
    Move-Item -Force -LiteralPath $temporaryPath -Destination $Path
}

function Write-ProgressCheckpoint {
    $checkpointItems = @(
        $summaryByIndex.Keys |
            Sort-Object |
            ForEach-Object { $summaryByIndex[$_] }
    )
    $successfulItems = @($checkpointItems | Where-Object { "$($_.status)" -eq "completed" })
    $unsuccessfulItems = @($checkpointItems | Where-Object { "$($_.status)" -ne "completed" })
    $checkpoint = [ordered]@{
        schemaVersion = 2
        runId = $movementRunId
        libraryRunId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $null } else { $LibraryRunId }
        startedAtUtc = $movementRunStartedAtUtc
        outcome = $script:MotionRunOutcome
        inputIdentitySha256 = $inputIdentitySha256
        approvedDefinitionsSha256 = $definitionsInputSha256
        effectiveDefinitionPlanSha256 = $effectiveWorkoutPlanInputSha256
        updatedAt = (Get-Date).ToUniversalTime().ToString("o")
        sourceWorkoutPlanPath = $resolvedWorkoutPlanJson
        sourceReferenceMappingPath = $persistedMappingPath
        sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
        workspaceRoot = $resolvedWorkspaceRoot
        motionSourceIdentity = $script:MotionSourceIdentity
        totalExerciseCount = $workItems.Count
        terminalExerciseCount = $checkpointItems.Count
        successfulExerciseCount = $successfulItems.Count
        unsuccessfulExerciseCount = $unsuccessfulItems.Count
        pendingExerciseCount = [Math]::Max(0, $workItems.Count - $checkpointItems.Count)
        pipeline = [ordered]@{
            pendingPrefetchCount = if (Get-Variable -Name pendingPrefetchItems -ErrorAction SilentlyContinue) { $pendingPrefetchItems.Count } else { 0 }
            pendingReviewCount = if (Get-Variable -Name pendingDiscoveryItems -ErrorAction SilentlyContinue) { $pendingDiscoveryItems.Count } else { 0 }
            pendingSourceDownloadCount = if (Get-Variable -Name pendingSourceDownloadItems -ErrorAction SilentlyContinue) { $pendingSourceDownloadItems.Count } else { 0 }
            pendingFallbackSourceDownloadCount = if (Get-Variable -Name pendingFallbackSourceDownloadItems -ErrorAction SilentlyContinue) { $pendingFallbackSourceDownloadItems.Count } else { 0 }
            pendingBakeCount = if (Get-Variable -Name pendingBakeItems -ErrorAction SilentlyContinue) {
                $pendingBakeItems.Count +
                    $(if (Get-Variable -Name pendingLegacyBakeItems -ErrorAction SilentlyContinue) { $pendingLegacyBakeItems.Count } else { 0 }) +
                    $(if (Get-Variable -Name pendingCompletionItems -ErrorAction SilentlyContinue) { $pendingCompletionItems.Count } else { 0 })
            } else { 0 }
            activePrefetchCount = if (Get-Variable -Name prefetchRunningJobs -ErrorAction SilentlyContinue) { $prefetchRunningJobs.Count } else { 0 }
            activeReviewCount = if (Get-Variable -Name discoveryRunningJobs -ErrorAction SilentlyContinue) { $discoveryRunningJobs.Count } else { 0 }
            activeSourceDownloadCount = if (Get-Variable -Name sourceDownloadRunningJobs -ErrorAction SilentlyContinue) { $sourceDownloadRunningJobs.Count } else { 0 }
            activeBakeCount = if (Get-Variable -Name bakeRunningJobs -ErrorAction SilentlyContinue) { $bakeRunningJobs.Count } else { 0 }
        }
        exercises = $checkpointItems
    }
    $temporaryCheckpointPath = "$progressCheckpointPath.tmp"
    $checkpoint | ConvertTo-Json -Depth 64 | Set-Content -LiteralPath $temporaryCheckpointPath -Encoding UTF8
    # A concurrent reader can hold the destination briefly; a single
    # Move-Item -Force has crashed whole runs with "Cannot create a file when
    # that file already exists" under that race. The checkpoint is advisory
    # progress state: retry, fall back to a copy, never fail the run over it.
    $checkpointSwapSucceeded = $false
    foreach ($swapAttempt in 1..5) {
        try {
            Move-Item -Force -LiteralPath $temporaryCheckpointPath -Destination $progressCheckpointPath -ErrorAction Stop
            $checkpointSwapSucceeded = $true
            break
        } catch {
            Start-Sleep -Milliseconds (50 * $swapAttempt)
        }
    }
    if (-not $checkpointSwapSucceeded) {
        try {
            Copy-Item -Force -LiteralPath $temporaryCheckpointPath -Destination $progressCheckpointPath -ErrorAction Stop
            Remove-Item -LiteralPath $temporaryCheckpointPath -Force -ErrorAction SilentlyContinue
            $checkpointSwapSucceeded = $true
        } catch {
            Write-Warning "Progress checkpoint swap failed after retries; keeping the previous checkpoint."
        }
    }
    try {
        $liveSummary = $null
        if (Test-Path -LiteralPath $summaryPath) {
            try { $liveSummary = Get-Content -LiteralPath $summaryPath -Raw | ConvertFrom-Json -ErrorAction Stop } catch {}
        }
        if (-not $liveSummary -or $liveSummary.runId -ne $movementRunId) {
            $liveSummary = [ordered]@{
                schemaVersion = 2
                runId = $movementRunId
                libraryRunId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $null } else { $LibraryRunId }
                outcome = $script:MotionRunOutcome
                startedAtUtc = $movementRunStartedAtUtc
                sourceWorkoutPlanPath = $resolvedWorkoutPlanJson
                sourceReferenceMappingPath = $persistedMappingPath
                sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
                workspaceRoot = $resolvedWorkspaceRoot
                inputIdentitySha256 = $inputIdentitySha256
                approvedDefinitionsSha256 = $definitionsInputSha256
                effectiveDefinitionPlanSha256 = $effectiveWorkoutPlanInputSha256
            }
        }
        $liveSummary.exercises = $checkpointItems
        $liveSummary.totalExerciseCount = $workItems.Count
        $liveSummary.terminalExerciseCount = $checkpointItems.Count
        $liveSummary.successfulExerciseCount = $successfulItems.Count
        $liveSummary.unsuccessfulExerciseCount = $unsuccessfulItems.Count
        $liveSummary.pendingExerciseCount = [Math]::Max(0, $workItems.Count - $checkpointItems.Count)
        $liveSummary.outcome = $script:MotionRunOutcome
        if ($liveSummary -is [System.Collections.IDictionary]) {
            $liveSummary['updatedAt'] = $checkpoint.updatedAt
        } else {
            $liveSummary | Add-Member -MemberType NoteProperty -Name 'updatedAt' -Value $checkpoint.updatedAt -Force
        }
        $liveSummary.generatedAt = $checkpoint.updatedAt
        Write-JsonAtomically -Path $summaryPath -Value $liveSummary
    } catch {
        Write-Warning "Could not refresh live movement summary; the progress checkpoint remains available. $($_.Exception.Message)"
    }
    Update-IncrementalMobilePackage -SuccessfulCount $successfulItems.Count
}

function Write-RunOutcomeArtifacts {
    param([string]$Outcome)
    if (-not (Get-Command Write-ProgressCheckpoint -ErrorAction SilentlyContinue)) { return }
    $script:MotionRunOutcome = $Outcome
    Write-ProgressCheckpoint
    $existingSummary = $null
    if (Test-Path -LiteralPath $summaryPath) {
        try { $existingSummary = Get-Content -LiteralPath $summaryPath -Raw | ConvertFrom-Json -ErrorAction Stop } catch {}
    }
    $items = @($summaryByIndex.Keys | Sort-Object | ForEach-Object { $summaryByIndex[$_] })
    $successes = @($items | Where-Object status -eq "completed").Count
    if ($existingSummary -and $existingSummary.runId -eq $movementRunId) {
        $existingSummary.exercises = $items
        $existingSummary.totalExerciseCount = $workItems.Count
        $existingSummary.terminalExerciseCount = $items.Count
        $existingSummary.successfulExerciseCount = $successes
        $existingSummary.unsuccessfulExerciseCount = $items.Count - $successes
        $existingSummary.pendingExerciseCount = [Math]::Max(0, $workItems.Count - $items.Count)
        $existingSummary.outcome = $Outcome
        $outcomeAtUtc = (Get-Date).ToUniversalTime().ToString("o")
        $existingSummary.completedAtUtc = if ($Outcome -eq "completed") { $outcomeAtUtc } else { $null }
        $existingSummary.stoppedAtUtc = if ($Outcome -eq "stopped") { $outcomeAtUtc } else { $null }
        $existingSummary.failedAtUtc = if ($Outcome -eq "failed") { $outcomeAtUtc } else { $null }
        Write-JsonAtomically -Path $summaryPath -Value $existingSummary
        return
    }
    if ($existingSummary) {
        $oldSummaryHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $summaryPath).Hash.Substring(0, 12)
        $archiveBase = "{0}.previous-{1}-{2}.json" -f $summaryPath, (Get-Item -LiteralPath $summaryPath).LastWriteTimeUtc.ToString("yyyyMMddTHHmmssZ"), $oldSummaryHash
        $archivePath = $archiveBase
        $archiveIndex = 1
        while (Test-Path -LiteralPath $archivePath) {
            $archivePath = "{0}.previous-{1}-{2}-{3}.json" -f $summaryPath, (Get-Item -LiteralPath $summaryPath).LastWriteTimeUtc.ToString("yyyyMMddTHHmmssZ"), $oldSummaryHash, $archiveIndex
            $archiveIndex += 1
        }
        Copy-Item -LiteralPath $summaryPath -Destination $archivePath
    }
    $partial = [ordered]@{
        schemaVersion = 2
        runId = $movementRunId
        libraryRunId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $null } else { $LibraryRunId }
        outcome = $Outcome
        startedAtUtc = $movementRunStartedAtUtc
        completedAtUtc = if ($Outcome -eq "completed") { (Get-Date).ToUniversalTime().ToString("o") } else { $null }
        stoppedAtUtc = if ($Outcome -eq "stopped") { (Get-Date).ToUniversalTime().ToString("o") } else { $null }
        failedAtUtc = if ($Outcome -eq "failed") { (Get-Date).ToUniversalTime().ToString("o") } else { $null }
        generatedAt = (Get-Date).ToUniversalTime().ToString("o")
        inputIdentitySha256 = $inputIdentitySha256
        approvedDefinitionsSha256 = $definitionsInputSha256
        effectiveDefinitionPlanSha256 = $effectiveWorkoutPlanInputSha256
        sourceWorkoutPlanPath = $resolvedWorkoutPlanJson
        sourceReferenceMappingPath = $persistedMappingPath
        sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
        workspaceRoot = $resolvedWorkspaceRoot
        totalExerciseCount = $workItems.Count
        terminalExerciseCount = $items.Count
        successfulExerciseCount = $successes
        unsuccessfulExerciseCount = $items.Count - $successes
        pendingExerciseCount = [Math]::Max(0, $workItems.Count - $items.Count)
        exercises = $items
    }
    Write-JsonAtomically -Path $summaryPath -Value $partial
}
$completedCount = 0
$pendingPrefetchItems = [System.Collections.Queue]::new()
$pendingDiscoveryItems = [System.Collections.Queue]::new()
$pendingSourceDownloadItems = [System.Collections.Queue]::new()
$pendingFallbackSourceDownloadItems = [System.Collections.Queue]::new()
$pendingBakeItems = [System.Collections.Queue]::new()
$pendingLegacyBakeItems = [System.Collections.Queue]::new()
$pendingCompletionItems = [System.Collections.Queue]::new()
foreach ($workItem in $workItems) {
    $indexKey = [string]$workItem.index
    Exit-IfMotionRunInterrupted
    if ($workItem.definitionReadinessStatus -eq "needs_definition_review") {
        Add-SchedulerTimelineItemEvent -WorkItem $workItem -FinalStatus "failed"
        $reason = if ([string]::IsNullOrWhiteSpace($workItem.definitionReadinessReason)) {
            "Target action definition is unresolved."
        } else { $workItem.definitionReadinessReason }
        $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "needs_definition_review" -ErrorMessage $reason -Stage "exercise_definition" -ExitCode 0
        $completedCount += 1
        Write-Host ("Needs definition review: {0} - clarify the target action before source selection." -f $workItem.exerciseName)
        continue
    }
    $existingSummary = if ($ReuseExistingSelected -and $existingSelectedSummaryChecked.ContainsKey($indexKey)) {
        $existingSelectedSummaryByIndex[$indexKey]
    } elseif ($ReuseExistingSelected) {
        Get-ExistingSelectedSummary -WorkItem $workItem
    } else {
        $null
    }
    if ($existingSummary) {
        $summaryByIndex[$workItem.index] = $existingSummary
        $completedCount += 1
        continue
    }
    if ($RetainedSelectionsOnly) {
        throw "Retained selection is missing or not approved for $($workItem.exerciseName). See $($workItem.exerciseWorkspace)\selected\revalidation.json. No new discovery or reconstruction started."
    }
    # Prepared candidates bypass discovery, prefetch, and source downloads
    # entirely: install the fixed source list and enqueue straight into bake.
    if ($preparedCandidatesBySlug.ContainsKey($workItem.exerciseSlug)) {
        if (-not (Test-Path -LiteralPath $workItem.exercisePlanPath)) {
            throw "Prepared candidates require the exercise plan to be seeded in the workspace: $($workItem.exercisePlanPath)"
        }
        Install-PreparedCandidatesJson `
            -SourcePath $preparedCandidatesBySlug[$workItem.exerciseSlug].candidatesJson `
            -DestinationPath $workItem.exerciseCandidatesPath `
            -ExerciseId $workItem.exerciseId `
            -ExerciseName $workItem.exerciseName `
            -ExerciseSlug $workItem.exerciseSlug
        Add-PreparedRetainedSourceInterval `
            -CandidatesJsonPath $workItem.exerciseCandidatesPath `
            -ExpectedVideoId $preparedCandidatesBySlug[$workItem.exerciseSlug].expectedVideoId `
            -ExpectedExerciseName $workItem.exerciseName `
            -RetainedSourceInterval $preparedCandidatesBySlug[$workItem.exerciseSlug].retainedSourceInterval
        $workItem.preparedCandidates = $true
        $workItem.primarySourceDownloadReused = $true
        "[$(Get-Date -Format o)] installed prepared candidates; skipping discovery and source download" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
        Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "prepared_candidates" -MarkEnqueued
        $pendingBakeItems.Enqueue($workItem)
        Write-Host ("Prepared candidates for {0}; enqueueing movement generation." -f $workItem.exerciseName)
        continue
    }
    # Incomplete fits keep discovery advancement disabled, but skip cold
    # rediscovery so retained RECONSTRUCTION/bake can finish this pass.
    if ($script:MotionSourceIdentityMatchesPriorRun -and
        -not $DisableStageResume -and
        -not $DisableMotionProcessingResume -and
        (Test-MotionProcessingResumeReady -WorkItem $workItem)) {
        $workItem.motionProcessingResumed = $true
        $workItem.primarySourceDownloadReused = $true
        "[$(Get-Date -Format o)] resumed incomplete motion processing; skipping rediscovery" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
        Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "motion_processing_resume" -MarkEnqueued
        $pendingBakeItems.Enqueue($workItem)
        Write-Host ("Resuming {0} at incomplete motion processing." -f $workItem.exerciseName)
        continue
    }
    if (-not $DisableStageResume -and -not $DisableMotionProcessingResume -and
        (Test-BakeStageReady -WorkItem $workItem)) {
        $workItem.bakeReused = $true
        "[$(Get-Date -Format o)] reused completed movement bake; resuming selected-output materialization" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
        Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "bake_stage_resume"
        $pendingCompletionItems.Enqueue($workItem)
        Write-Host ("Resuming {0} at selected-output materialization." -f $workItem.exerciseName)
        continue
    }
    $resumeCandidates = $null
    if (-not $DisableStageResume -and (Test-Path -LiteralPath $workItem.exerciseCandidatesPath)) {
        try {
            $resumeCandidates = Get-Content -LiteralPath $workItem.exerciseCandidatesPath -Raw | ConvertFrom-ReconstructionJson
        } catch { }
    }
    if (-not $DisableStageResume -and (Test-DiscoveryStageReady -WorkItem $workItem -Payload $resumeCandidates)) {
        $workItem.discoveryReused = $true
        $candidateCounts = Get-CandidateManifestCounts -Path $workItem.exerciseCandidatesPath -Payload $resumeCandidates
        $workItem.candidateCount = $candidateCounts.candidateCount
        $definitionReviewReason = Get-DefinitionReviewReason -Payload $resumeCandidates
        if ($null -ne $definitionReviewReason) {
            Add-SchedulerTimelineItemEvent -WorkItem $workItem -FinalStatus "failed"
            $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "needs_definition_review" -ErrorMessage $definitionReviewReason -Stage "exercise_definition" -ExitCode 0
            $completedCount += 1
            Write-Host ("Needs definition review: {0} - clarify the target action before source selection." -f $workItem.exerciseName)
            Write-ProgressCheckpoint
            continue
        }
        $workItem.hasFallbackSourceDownloads = (
            $workItem.hasFallbackSourceDownloads -and
            $candidateCounts.recommendedCount -gt 1
        )
        "[$(Get-Date -Format o)] reused completed source discovery" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8

        if (Test-SourceDownloadStageReady -WorkItem $workItem -Kind "primary") {
            $workItem.primarySourceDownloadReused = $true
            "[$(Get-Date -Format o)] reused completed primary source downloads" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
            Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "discovery_resume" -MarkEnqueued
            $pendingBakeItems.Enqueue($workItem)
            if ($workItem.hasFallbackSourceDownloads) {
                if (Test-SourceDownloadStageReady -WorkItem $workItem -Kind "fallback") {
                    $workItem.fallbackSourceDownloadReused = $true
                    "[$(Get-Date -Format o)] reused completed fallback source downloads" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
                } else {
                    $pendingFallbackSourceDownloadItems.Enqueue($workItem)
                }
            }
            Write-Host ("Resuming {0} at movement generation." -f $workItem.exerciseName)
        } else {
            $pendingSourceDownloadItems.Enqueue($workItem)
            Write-Host ("Resuming {0} at source download." -f $workItem.exerciseName)
        }
        continue
    }
    if (-not $workItem.sourceReviewBudgetReady) {
        $budgetReason = [string]$workItem.sourceReviewBudgetReadiness.stopReason
        if ([string]::IsNullOrWhiteSpace($budgetReason)) { $budgetReason = "source_turn_budget_unavailable" }
        $message = "Source review budget is exhausted ($budgetReason); retained source/reconstruction work remains resumable, but no new discovery was started."
        Add-SchedulerTimelineItemEvent -WorkItem $workItem -FinalStatus "failed"
        $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "needs_source_review" -ErrorMessage $message -Stage "source_review" -ExitCode 0
        $completedCount += 1
        Write-Host ("Needs source review: {0} - {1}" -f $workItem.exerciseName, $budgetReason)
        Write-ProgressCheckpoint
        continue
    }
    if ($CpuPrefetchDuringBake) {
        if (-not $DisableStageResume -and (Test-CandidatePrefetchReady -WorkItem $workItem)) {
            $workItem.prefetchReused = $true
            "[$(Get-Date -Format o)] reused unchanged CPU/network candidate prefetch" | Add-Content -LiteralPath $workItem.logPath -Encoding UTF8
            $pendingDiscoveryItems.Enqueue($workItem)
        } else {
            $pendingPrefetchItems.Enqueue($workItem)
        }
    } else {
        $pendingDiscoveryItems.Enqueue($workItem)
    }
}
Optimize-PendingBakeQueue -Queue $pendingBakeItems
Write-ProgressCheckpoint
Write-RunOutcomeArtifacts -Outcome "running"

$overallStartedAt = Get-Date
$runningStagedWaveHighWater = 0
if ($pendingPrefetchItems.Count -gt 0 -or $pendingDiscoveryItems.Count -gt 0 -or $pendingSourceDownloadItems.Count -gt 0 -or $pendingFallbackSourceDownloadItems.Count -gt 0 -or $pendingBakeItems.Count -gt 0 -or $pendingLegacyBakeItems.Count -gt 0 -or $pendingCompletionItems.Count -gt 0) {
    $prefetchRunningJobs = @()
    $discoveryRunningJobs = @()
    $sourceDownloadRunningJobs = @()
    $bakeRunningJobs = @()
    $discoveryCompletedCount = 0
    $bakeCompletedCount = 0
    $bakeTotalCount = $pendingBakeItems.Count
    $stagedWaveIndex = 0
    # Absolute cadence from run start (slot 0, 1, 2, ...) so reports stay on
    # ProgressIntervalSeconds boundaries instead of drifting after each late poll.
    $lastProgressSlot = -1
    $warmGvhmrWorkerInstance = $null
    $script:GvhmrWorkerStartedOnce = $false
    $schedulerCompleted = $false
    $reusedCount = $completedCount
    if ($reusedCount -gt 0) {
        Write-Host "Generating movements for $($workItems.Count) exercises. $reusedCount already have a selected movement, $($workItems.Count - $reusedCount) remaining."
    } else {
        Write-Host "Generating movements for $($workItems.Count) exercises."
    }
    try {
        while (
            $pendingPrefetchItems.Count -gt 0 -or
            $prefetchRunningJobs.Count -gt 0 -or
            $pendingDiscoveryItems.Count -gt 0 -or
            $discoveryRunningJobs.Count -gt 0 -or
            $pendingSourceDownloadItems.Count -gt 0 -or
            $pendingFallbackSourceDownloadItems.Count -gt 0 -or
            $sourceDownloadRunningJobs.Count -gt 0 -or
            $pendingBakeItems.Count -gt 0 -or
            $pendingLegacyBakeItems.Count -gt 0 -or
            $pendingCompletionItems.Count -gt 0 -or
            $bakeRunningJobs.Count -gt 0
        ) {
            if (Test-MotionRunCancelRequested) {
                break
            }
            Assert-MotionRuntimeHealthy
            if ($script:IncrementalPackageJob) {
                Update-IncrementalMobilePackage -SuccessfulCount $script:RequestedPackageCount
            }
            if ($null -ne $warmGvhmrWorkerInstance) {
                $workersToCheck = if ($warmGvhmrWorkerInstance.PSObject.Properties.Name -contains "workers") {
                    @($warmGvhmrWorkerInstance.workers)
                } else {
                    @($warmGvhmrWorkerInstance)
                }
                $workerFailure = $false
                foreach ($workerToCheck in $workersToCheck) {
                    $workerRunning = (Invoke-BoundedMotionDocker -Arguments @("inspect", "-f", "{{.State.Running}}", $workerToCheck.containerName) 2>$null)
                    if ($LASTEXITCODE -ne 0 -or "$workerRunning".Trim().ToLowerInvariant() -ne "true") {
                        $workerFailure = $true
                        break
                    }
                }
                if ($workerFailure) {
                    if ($bakeRunningJobs.Count -gt 0) {
                        Write-Host "Motion extractor stopped for the expected GPU model handoff; it will be restarted before the next extraction."
                    } else {
                        Write-Warning "Motion extractor exited while idle; it will be restarted before the next extraction."
                    }
                    Stop-GvhmrWarmWorker -Worker $warmGvhmrWorkerInstance
                    $warmGvhmrWorkerInstance = $null
                }
            }
            if ($effectiveSharedLlamaServer) {
                if ($null -ne $sharedLlamaServerInstance) {
                    # A quiescing client stops the server process itself; the
                    # supervisor just tends the heartbeat and notices death.
                    $serverRuntimeState = Get-MotionServiceRuntimeState `
                        -RuntimeOwner $sharedLlamaServerInstance.runtimeOwner
                    if ($serverRuntimeState -eq "stopped") {
                        $sharedLlamaServerRestartRequired = $true
                        if ($bakeRunningJobs.Count -gt 0) {
                            Write-Host "Shared llama.cpp server stopped for an exclusive GPU phase; restart is deferred until that phase ends."
                        }
                        $sharedLlamaServerInstance = $null
                    } elseif ($serverRuntimeState -eq "running") {
                        Update-SharedLlamaServerHeartbeat -SessionDir $resolvedSharedLlamaServerSessionDir
                    } else {
                        throw "Shared llama.cpp server process identity is unverified; refusing to restart or assume it is healthy: $resolvedSharedLlamaServerSessionDir"
                    }
                }
                if ($null -eq $sharedLlamaServerInstance -and -not $AttachExistingSharedLlamaServer) {
                    $bakeRestartCounts = Get-SharedLlamaBakeRestartCounts -RunningJobs $bakeRunningJobs
                }
                if (
                    $null -eq $sharedLlamaServerInstance -and
                    -not $AttachExistingSharedLlamaServer -and
                    (Test-SharedLlamaServerRestartAdmission `
                        -RestartRequired $sharedLlamaServerRestartRequired `
                        -StartRequested (Test-Path -LiteralPath (Join-Path $resolvedSharedLlamaServerSessionDir "start_requested.json")) `
                        -ReadyMarkerExists (Test-Path -LiteralPath (Join-Path $resolvedSharedLlamaServerSessionDir "ready.json")) `
                        -LiveExclusiveHandoffActive (Test-SharedLlamaExclusiveHandoffActive -SessionDir $resolvedSharedLlamaServerSessionDir) `
                        -SafeBakeRunningJobCount $bakeRestartCounts.safeBakeRunningJobCount `
                        -UnsafeBakeRunningJobCount $bakeRestartCounts.unsafeBakeRunningJobCount `
                        -PrefetchRunningJobCount $prefetchRunningJobs.Count `
                        -PendingPrefetchCount $pendingPrefetchItems.Count `
                        -DiscoveryRunningJobCount $discoveryRunningJobs.Count `
                        -PendingDiscoveryCount $pendingDiscoveryItems.Count `
                        -PendingLegacyBakeCount $pendingLegacyBakeItems.Count)
                ) {
                    # Restart after an observed exit even when ready.json is
                    # stale. Staged-wave checkpoints admit startup only after
                    # RECONSTRUCTION has released the GPU; unknown phases remain blocked.
                    # Start-SharedLlamaServer clears stale markers.
                    $sharedLlamaServerInstance = Start-SharedLlamaServer -SessionDir $resolvedSharedLlamaServerSessionDir
                    if ($null -ne $sharedLlamaServerInstance) {
                        $sharedLlamaServerRestartRequired = $false
                    }
                }
            }
            while (
                $pendingPrefetchItems.Count -gt 0 -and
                $prefetchRunningJobs.Count -lt $PrefetchWorkers -and
                (@($pendingDiscoveryItems | Where-Object { -not $_.prefetchReused }).Count + $prefetchRunningJobs.Count) -lt $PrefetchQueueDepth
            ) {
                $prefetchRunningJobs += Start-CandidatePrefetchJob -WorkItem ($pendingPrefetchItems.Dequeue())
                Write-ProgressCheckpoint
            }

            $activeBakeCount = @($bakeRunningJobs | Where-Object { -not $_.IsStagedCompletion }).Count
            # Keep the extractor resident while a staged batch is still filling
            # from the ready queue; stopping here forced a cold model reload
            # during the admission wait even though reconstruction work remained.
            if (
                $null -ne $warmGvhmrWorkerInstance -and
                $pendingBakeItems.Count -eq 0 -and
                $pendingLegacyBakeItems.Count -eq 0 -and
                $activeBakeCount -eq 0
            ) {
                Stop-GvhmrWarmWorker -Worker $warmGvhmrWorkerInstance
                $warmGvhmrWorkerInstance = $null
            }

            $stagedWaveAdmission = Test-StagedWaveOverlapAdmission `
                -BakeRunningJobs $bakeRunningJobs `
                -PendingLegacyBakeItemCount $pendingLegacyBakeItems.Count `
                -MaxConcurrentStagedWaves $stagedRequestLimit `
                -DownstreamLimit $stagedDownstreamLimit `
                -ContinuousItems:$continuousItems
            if ($stagedWaveAdmission.runningStagedWaveCount -gt $runningStagedWaveHighWater) {
                $runningStagedWaveHighWater = $stagedWaveAdmission.runningStagedWaveCount
            }
            # On an exclusive device, yield at the next safe discovery
            # checkpoint as soon as one reconstruction can be admitted.
            $stagedWaveReady = $stagedWavesEnabled -and $pendingBakeItems.Count -gt 0
            $shouldYieldDiscoveryForStagedWave = (
                $stagedWaveReady -and $stagedWaveAdmission.admitted -and $avoidGpuDiscoveryBakeOverlap
            )
            if ($shouldYieldDiscoveryForStagedWave) {
                foreach ($discoveryJob in $discoveryRunningJobs) {
                    $yieldRequestPath = Join-Path (Split-Path -Parent $discoveryJob.WorkItem.exerciseCandidatesPath) 'discovery_yield.request'
                    if (-not (Test-Path -LiteralPath $yieldRequestPath)) {
                        [System.IO.File]::WriteAllText($yieldRequestPath, 'Reconstruction ready; save completed reviews and yield.')
                        Write-Host ("Discovery yield requested: {0} - reconstruction is ready." -f $discoveryJob.WorkItem.exerciseName)
                    }
                }
            }
            # Do not launch work that the ready-wave yield above will immediately pause.
            $canLaunchDiscovery = -not $shouldYieldDiscoveryForStagedWave -and -not (
                $avoidGpuDiscoveryBakeOverlap -and
                (
                    $pendingBakeItems.Count -gt 0 -or
                    @($bakeRunningJobs | Where-Object { -not $_.IsStagedCompletion }).Count -gt 0 -or
                    $pendingLegacyBakeItems.Count -gt 0
                )
            )
            while ($canLaunchDiscovery -and $pendingDiscoveryItems.Count -gt 0 -and
                $discoveryRunningJobs.Count -lt $resolvedDiscoveryWorkers -and
                ($discoveryRunningJobs.Count + $pendingSourceDownloadItems.Count +
                    $pendingFallbackSourceDownloadItems.Count) -lt $PrefetchQueueDepth) {
                $discoveryRunningJobs += Start-InitialDiscoveryJob -WorkItem ($pendingDiscoveryItems.Dequeue())
                Write-ProgressCheckpoint
            }

            while ($pendingSourceDownloadItems.Count -gt 0 -and $sourceDownloadRunningJobs.Count -lt $SourceDownloadWorkers -and
                ($pendingBakeItems.Count + $sourceDownloadRunningJobs.Count) -lt $readyQueueLimit) {
                $primaryDownloadItem = $pendingSourceDownloadItems.Dequeue()
                $sourceDownloadRunningJobs += Start-SourceDownloadJob -WorkItem $primaryDownloadItem -Arguments $primaryDownloadItem.primarySourceDownloadArgs -Kind "primary"
                Write-ProgressCheckpoint
            }
            while ($pendingFallbackSourceDownloadItems.Count -gt 0 -and $sourceDownloadRunningJobs.Count -lt $SourceDownloadWorkers) {
                $fallbackDownloadItem = $pendingFallbackSourceDownloadItems.Dequeue()
                $sourceDownloadRunningJobs += Start-SourceDownloadJob -WorkItem $fallbackDownloadItem -Arguments $fallbackDownloadItem.fallbackSourceDownloadArgs -Kind "fallback"
                Write-ProgressCheckpoint
            }

            $canLaunchBake = -not (
                $avoidGpuDiscoveryBakeOverlap -and
                $discoveryRunningJobs.Count -gt 0
            )

            # Continuous requests share bounded service pools. Legacy waves
            # still wait for a compatible checkpoint before overlapping.
            $canStartStagedWave = (
                $stagedWaveReady -and $canLaunchBake -and $stagedWaveAdmission.admitted
            )

            # Validation, video conversion and artifact copies run independently
            # of the GPU workers. Only this supervisor commits summary updates.
            $runningCompletionJobCount = Get-FlaggedJobCount -Jobs $bakeRunningJobs -FlagPropertyName "IsStagedCompletion"
            while ($pendingCompletionItems.Count -gt 0 -and $runningCompletionJobCount -lt $completionWorkerLimit) {
                $bakeRunningJobs += Start-StagedResultCompletionJob -WorkItem ($pendingCompletionItems.Dequeue())
                $runningCompletionJobCount += 1
                Write-ProgressCheckpoint
            }

            $lazyWarmWorkerSessionDir = $resolvedGvhmrWorkerSessionDir
            $lazyWarmWorkerScriptPath = $gvhmrWarmWorkerScriptPath
            $lazyWarmWorkerEffective = $effectiveWarmGvhmrWorker
            $workerStartMarkers = if (-not $lazyWarmWorkerEffective) {
                @()
            } elseif ($effectiveGvhmrStageSplit) {
                @(
                    (Join-Path $lazyWarmWorkerSessionDir 'preprocess/start_requested.json'),
                    (Join-Path $lazyWarmWorkerSessionDir 'predict/start_requested.json')
                )
            } else {
                @((Join-Path $lazyWarmWorkerSessionDir 'start_requested.json'))
            }
            $lazyWorkerRequested = $lazyWarmWorkerEffective -and $activeBakeCount -gt 0 -and @(
                $workerStartMarkers | Where-Object { Test-Path -LiteralPath $_ }
            ).Count -gt 0
            # A warm CUDA worker may load models during startup. Only start it
            # after its requesting Python stage has acquired the shared GPU
            # lease; speculative starts from the pending queue bypass that
            # admission boundary.
            if ($canLaunchBake -and $lazyWorkerRequested -and $null -eq $warmGvhmrWorkerInstance -and $lazyWarmWorkerEffective) {
                $warmGvhmrWorkerInstance = Start-GvhmrWarmWorker `
                    -SessionDir $lazyWarmWorkerSessionDir `
                    -MountRoot $resolvedWorkspaceRoot `
                    -WorkerScriptPath $lazyWarmWorkerScriptPath `
                    -StageSplit:$effectiveGvhmrStageSplit
                foreach ($startMarker in $workerStartMarkers) {
                    Remove-Item -LiteralPath $startMarker -Force -ErrorAction SilentlyContinue
                }
            }

            $availableRequests = if ($continuousItems) {
                # Reserve a completion slot for each new request before dispatch.
                $waitingOutputs = @($pendingCompletionItems | Where-Object { $_ -and -not $_.bakeReused }).Count
                $running = $stagedWaveAdmission.runningStagedWaveCount
                [Math]::Min(
                    $stagedRequestLimit - $running + [int]$stagedWaveAdmission.downstreamCount,
                    $stagedRequestLimit + $stagedDownstreamLimit - $running - $waitingOutputs
                )
            } else { 1 }
            if ($canStartStagedWave) { Optimize-PendingBakeQueue -Queue $pendingBakeItems }
            while ($canStartStagedWave -and $availableRequests -gt 0 -and $pendingBakeItems.Count -gt 0) {
                $availableRequests--
                $stagedWaveAdmissionReason = if ($stagedWaveAdmission.runningStagedWaveCount -gt 0) {
                    "overlap_admission"
                } else { "ready_item_available" }
                # One manifest per exercise, including on an exclusive device.
                # Device policy limits concurrent requests, not cohort size.
                $waveItem = $pendingBakeItems.Dequeue()
                $waveItem.PSObject.Properties.Remove('PendingBakePriority')
                $waveItems = @($waveItem)
                $stagedWaveIndex += 1
                $stagedWaveJob = Start-StagedBakeWaveJob -WorkItems $waveItems -WaveIndex $stagedWaveIndex
                $bakeRunningJobs += $stagedWaveJob
                $stagedWaveAdmittedAtUtc = Get-SchedulerTimelineTimestamp
                Add-SchedulerTimelineWaveEvent `
                    -WaveId $stagedWaveJob.WaveId `
                    -AdmissionReason $stagedWaveAdmissionReason `
                    -ItemCount $waveItems.Count `
                    -ConcurrentWaveCountAtAdmission $stagedWaveAdmission.runningStagedWaveCount `
                    -Timestamp $stagedWaveAdmittedAtUtc
                foreach ($waveItem in $waveItems) {
                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -WaveId $stagedWaveJob.WaveId -MarkAdmitted -Timestamp $stagedWaveAdmittedAtUtc
                }
                $stagedWaveAdmission.runningStagedWaveCount++
                $runningStagedWaveHighWater = [Math]::Max($runningStagedWaveHighWater, $stagedWaveAdmission.runningStagedWaveCount)
                Write-ProgressCheckpoint
            }

            # Staged fallbacks can re-enter GPU-backed discovery. Run these
            # jobs literally one at a time so independent llama.cpp/YOLO
            # subprocesses cannot wait on each other's server or GPU lock.
            $activeBakeCount = @($bakeRunningJobs | Where-Object { -not $_.IsStagedCompletion }).Count
            if ($canLaunchBake -and $pendingLegacyBakeItems.Count -gt 0 -and $activeBakeCount -eq 0) {
                $activeBakeCount++
                $legacyItem = $pendingLegacyBakeItems.Dequeue()
                # This item already ran in the staged wave. Skip the exact
                # terminal windows so the individual fallback can only do new
                # work and then expand discovery if none remain.
                $useExistingForLegacyPass = -not (
                    $legacyItem.PSObject.Properties.Name -contains "individualRetryPassCount" -and
                    [int]$legacyItem.individualRetryPassCount -gt 0
                )
                $bakeRunningJobs += Start-BakeJob `
                    -WorkItem $legacyItem `
                    -UseExistingCandidatesForFirstAttempt $useExistingForLegacyPass `
                    -ReusePreviousTerminalResults $true
                Write-ProgressCheckpoint
            }

            while (-not $stagedWavesEnabled -and $canLaunchBake -and $pendingBakeItems.Count -gt 0 -and $activeBakeCount -lt $resolvedBakeWorkers) {
                $activeBakeCount++
                $bakeRunningJobs += Start-BakeJob `
                    -WorkItem ($pendingBakeItems.Dequeue()) `
                    -UseExistingCandidatesForFirstAttempt $true `
                    -ReusePreviousTerminalResults $ReuseExistingSelected
                Write-ProgressCheckpoint
            }

            $runningJobs = @($prefetchRunningJobs + $discoveryRunningJobs + $sourceDownloadRunningJobs + $bakeRunningJobs)
            if ($runningJobs.Count -eq 0) {
                continue
            }

            Receive-StagedWaveReadyItems -RunningJobs $bakeRunningJobs -CompletionQueue $pendingCompletionItems
            Write-StagedWaveProgressUpdates -RunningJobs $runningJobs
            if ($DetailedProgressLogs) {
                Write-LiveLogUpdates -RunningJobs $runningJobs
            }
            $now = Get-Date
            $progressInterval = [Math]::Max(1, [int]$ProgressIntervalSeconds)
            $progressSlot = [int][Math]::Floor(($now - $overallStartedAt).TotalSeconds / $progressInterval)
            if ($progressSlot -gt $lastProgressSlot) {
                $successfulCount = @($summaryByIndex.Values | Where-Object { "$($_.status)" -eq "completed" }).Count
                $unsuccessfulCount = @($summaryByIndex.Values | Where-Object { "$($_.status)" -ne "completed" }).Count
                Write-Host ("Queues: {0} prep | {1} review | {2} ready | {3} batch" -f $pendingPrefetchItems.Count, $pendingDiscoveryItems.Count, $pendingBakeItems.Count, $bakeRunningJobs.Count)
                foreach ($reviewJob in $discoveryRunningJobs) {
                    $reviewProgressPath = Join-Path (Split-Path -Parent $reviewJob.WorkItem.exerciseCandidatesPath) "youtube_discovery_progress.jsonl"
                    try {
                        $latestReview = Get-Content -LiteralPath $reviewProgressPath -Tail 1 -ErrorAction Stop | ConvertFrom-Json
                        if ($latestReview.event -eq 'candidate_review_batch_completed') {
                            Write-Host ("Reviewing: {0} | {1}/{2} new candidates this turn | {3} suitable" -f $reviewJob.WorkItem.exerciseName, $latestReview.turnReviewedCandidateCount, $DiscoveryCandidateBudget, $latestReview.suitableCandidateCount)
                        }
                    } catch { Write-Verbose "Review progress is not available yet." }
                }
                Write-ProgressSnapshot -Stage "Pipeline" -StartedAt $overallStartedAt -RunningJobs $runningJobs -SuccessfulCount $successfulCount -UnsuccessfulCount $unsuccessfulCount -ProcessedCount $completedCount -TotalCount $workItems.Count -PendingCount ($pendingPrefetchItems.Count + $pendingDiscoveryItems.Count + $pendingSourceDownloadItems.Count + $pendingFallbackSourceDownloadItems.Count + $pendingBakeItems.Count + $pendingLegacyBakeItems.Count + $pendingCompletionItems.Count) -DetailedLogs:$DetailedProgressLogs
                $lastProgressSlot = $progressSlot
            }

            $secondsUntilNextProgress = (($lastProgressSlot + 1) * $progressInterval) - ((Get-Date) - $overallStartedAt).TotalSeconds
            $jobWaitSeconds = 2
            if ($secondsUntilNextProgress -lt $jobWaitSeconds) {
                $jobWaitSeconds = [Math]::Max(0, [int][Math]::Ceiling($secondsUntilNextProgress))
            }
            foreach ($outputJob in $bakeRunningJobs) {
                if ($outputJob.IsStagedCompletion) {
                    Stop-ExpiredOutputJob -Job $outputJob -TimeoutSeconds $OutputTimeoutSeconds
                }
            }
            # Harvest all terminal jobs; -Any alone starves waves behind replenished upstream jobs.
            $finishedJobs = @($runningJobs | Where-Object { $_.State -in @('Completed', 'Failed', 'Stopped') })
            if ($finishedJobs.Count -eq 0) {
                Wait-Job -Job $runningJobs -Any -Timeout $jobWaitSeconds | Out-Null
                $finishedJobs = @($runningJobs | Where-Object { $_.State -in @('Completed', 'Failed', 'Stopped') })
            }
            if (Test-MotionRunCancelRequested) {
                break
            }
            Assert-MotionRuntimeHealthy
            if ($finishedJobs.Count -eq 0) {
                continue
            }

            $prefetchJobIds = @($prefetchRunningJobs | ForEach-Object { $_.Id })
            $discoveryJobIds = @($discoveryRunningJobs | ForEach-Object { $_.Id })
            $sourceDownloadJobIds = @($sourceDownloadRunningJobs | ForEach-Object { $_.Id })
            $bakeJobIds = @($bakeRunningJobs | ForEach-Object { $_.Id })
            $interruptedBatch = $null
            $stagedJobs = @($bakeRunningJobs | Where-Object { $_.IsStagedWave })
            if ($stagedJobs.Count -gt 0) {
                $interruptedBatch = Get-InterruptedSourceBatchStates -Jobs $stagedJobs
                if ($interruptedBatch) {
                    $finishedJobs += @($stagedJobs | Where-Object { $_.Id -notin $finishedJobs.Id })
                }
            }
            foreach ($job in $finishedJobs) {
                Exit-IfMotionRunInterrupted
                if ($prefetchJobIds -contains $job.Id) {
                    $workItem = $job.WorkItem
                    $jobResult = $null
                    $errorMessage = $null
                    try {
                        $received = @(Receive-Job -Job $job -Wait -ErrorAction Stop)
                        if ($received.Count -gt 0) {
                            $jobResult = $received[-1]
                        }
                    } catch {
                        $errorMessage = $_.Exception.Message
                    } finally {
                        Remove-Job -Job $job -Force
                    }
                    $prefetchSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $jobResult -Name "prefetchSeconds")
                    if ($null -ne $prefetchSeconds) {
                        $workItem.prefetchSeconds = Add-OptionalSeconds -Current $workItem.prefetchSeconds -Value $prefetchSeconds
                    }
                    if (-not $jobResult -or $jobResult.exitCode -ne 0) {
                        $exitCode = if ($jobResult) { $jobResult.exitCode } else { "unknown" }
                        if ([string]::IsNullOrWhiteSpace($errorMessage)) {
                            $errorMessage = "python candidate prefetch command failed with exit code $exitCode. See log: $($workItem.logPath)"
                        }
                        Write-Warning "Candidate prefetch failed for $($workItem.exerciseName); continuing through normal discovery. $errorMessage"
                        $pendingDiscoveryItems.Enqueue($workItem)
                    } else {
                        $pendingDiscoveryItems.Enqueue($workItem)
                    }
                } elseif ($discoveryJobIds -contains $job.Id) {
                    $workItem = $job.WorkItem
                    $jobResult = $null
                    $status = "completed"
                    $errorMessage = $null
                    try {
                        $received = @(Receive-Job -Job $job -Wait -ErrorAction Stop)
                        if ($received.Count -gt 0) {
                            $jobResult = $received[-1]
                        }
                    } catch {
                        $status = "failed"
                        $errorMessage = $_.Exception.Message
                    } finally {
                        Remove-Job -Job $job -Force
                    }

                    if ($status -eq "completed" -and (-not $jobResult -or $jobResult.exitCode -ne 0)) {
                        $status = "failed"
                        $exitCode = if ($jobResult) { $jobResult.exitCode } else { "unknown" }
                        $errorMessage = "python initial discovery command failed with exit code $exitCode. See log: $($workItem.logPath)"
                    }

                    $discoverySeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $jobResult -Name "discoverySeconds")
                    if ($null -eq $discoverySeconds) {
                        $discoverySeconds = 0.0
                    }
                    $workItem.discoverySeconds = Add-OptionalSeconds -Current $workItem.discoverySeconds -Value $discoverySeconds
                    if ($status -eq "completed" -and $jobResult -and $jobResult.exitCode -eq 0) {
                        Add-DiscoveryTurnUsage -WorkItem $workItem
                    }
                    $initialDiscoveryAttempts = @(Get-ObjectProperty -Object $jobResult -Name "attempts")
                    $workItem.discoveryAttemptCount = [int]$workItem.discoveryAttemptCount + [Math]::Max(1, $initialDiscoveryAttempts.Count)
                    $workItem.candidateCount = Get-ObjectProperty -Object $jobResult -Name "candidateCount"
                    if ($initialDiscoveryAttempts.Count -gt 0) {
                        $workItem.attempts += $initialDiscoveryAttempts
                    } else {
                        $workItem.attempts += [ordered]@{
                            attemptIndex = 1
                            stage = "initial_discovery"
                            exitCode = if ($jobResult) { $jobResult.exitCode } else { $null }
                            targetSuitableCount = if ($jobResult) { $jobResult.targetSuitableCount } else { $workItem.candidateReviewTargetSuitableCount }
                            candidateCount = if ($jobResult) { $jobResult.candidateCount } else { 0 }
                            recommendedCount = if ($jobResult) { $jobResult.recommendedCount } else { 0 }
                            elapsedSeconds = $discoverySeconds
                        }
                    }

                    # Optional discovery must never strand the original approved video.
                    # Its immutable manifest and exact next-window cursor are still valid.
                    if ($workItem.alternateVideoFallback -and -not $jobResult.definitionReviewReason -and
                        ($status -eq "failed" -or [int]$jobResult.recommendedCount -lt 2)) {
                        Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "resume_original_video" -MarkEnqueued
                        $pendingBakeItems.Enqueue($workItem)
                        $discoveryCompletedCount += 1
                        continue
                    }
                    if ($workItem.alternateVideoFallback) { $workItem.alternateVideoFallback = $null }
                    if ($status -eq "failed") {
                        Write-Host ("Could not find a source for {0}. See {1}" -f $workItem.exerciseName, $workItem.logPath)
                        $discoveryExitCode = if ($jobResult) { $jobResult.exitCode } else { "unknown" }
                        $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "failed" -ErrorMessage $errorMessage -Stage "initial_discovery" -ExitCode $discoveryExitCode
                        $completedCount += 1
                        Write-ProgressCheckpoint
                    } elseif ($jobResult -and -not [string]::IsNullOrWhiteSpace([string]$jobResult.definitionReviewReason)) {
                        Add-SchedulerTimelineItemEvent -WorkItem $workItem -FinalStatus "failed"
                        $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "needs_definition_review" -ErrorMessage ([string]$jobResult.definitionReviewReason) -Stage "exercise_definition" -ExitCode 0
                        $completedCount += 1
                        Write-Host ("Needs definition review: {0} - clarify the target action before source selection." -f $workItem.exerciseName)
                        Write-ProgressCheckpoint
                    } else {
                        $recommendedCount = [int](Get-ObjectProperty -Object $jobResult -Name "recommendedCount")
                        $discoveryStopReason = $null
                        try {
                            $discoveryManifest = Get-Content -LiteralPath $workItem.exerciseCandidatesPath -Raw | ConvertFrom-ReconstructionJson
                            $discoveryTurn = @($discoveryManifest.exercises)[0].candidateExpansion.discoveryTurn
                            $discoveryStopReason = Get-ObjectProperty -Object $discoveryTurn -Name 'stopReason'
                        } catch {
                            $discoveryStopReason = $null
                        }
                        $workItem.hasFallbackSourceDownloads = (
                            $workItem.hasFallbackSourceDownloads -and
                            $recommendedCount -gt 1
                        )
                        if ($recommendedCount -eq 0 -and (Resume-YieldedDiscovery -WorkItem $workItem -PendingQueue $pendingDiscoveryItems)) {
                            Write-Host ("Paused: {0} - discovery will resume after reconstruction with its remaining allowance." -f $workItem.exerciseName)
                            Write-ProgressCheckpoint
                            continue
                        } elseif ($recommendedCount -eq 0 -and
                            $discoveryStopReason -ne 'scheduler_yield' -and
                            (Set-BoundedSourceRecoveryDiscovery `
                                -WorkItem $workItem `
                                -WaveState $null `
                                -CandidateBudget $DiscoveryCandidateBudget `
                                -TimeBudgetSeconds $DiscoveryTimeBudgetSeconds)) {
                            $pendingDiscoveryItems.Enqueue($workItem)
                            Write-Host ("Continuing {0} discovery with remaining per-exercise allowance; completed candidate reviews will be reused." -f $workItem.exerciseName)
                            Write-ProgressCheckpoint
                            continue
                        } elseif ($recommendedCount -eq 0) {
                            Write-Host ("Deferred: {0} - no suitable source within the bounded discovery allowance; saved reviews will be reused." -f $workItem.exerciseName)
                            $summaryByIndex[$workItem.index] = New-TerminalExerciseSummary -WorkItem $workItem -Status "no_selection" -ErrorMessage "No suitable source within the bounded discovery allowance." -Stage "initial_discovery" -ExitCode 0
                            $completedCount += 1
                            Write-ProgressCheckpoint
                        } else {
                            $pendingSourceDownloadItems.Enqueue($workItem)
                            $bakeTotalCount += 1
                        }
                    }
                    $discoveryCompletedCount += 1
                } elseif ($sourceDownloadJobIds -contains $job.Id) {
                    $workItem = $job.WorkItem
                    $downloadKind = $job.DownloadKind
                    $jobResult = $null
                    try {
                        $received = @(Receive-Job -Job $job -Wait -ErrorAction Stop)
                        if ($received.Count -gt 0) {
                            $jobResult = $received[-1]
                        }
                    } catch {
                        Write-Warning "Full-source prefetch job failed for $($workItem.exerciseName); bake will retry missing sources. $($_.Exception.Message)"
                    } finally {
                        Remove-Job -Job $job -Force
                    }
                    $sourceDownloadSeconds = Get-OptionalDouble -Value (Get-ObjectProperty -Object $jobResult -Name "sourceDownloadSeconds")
                    if ($null -ne $sourceDownloadSeconds) {
                        $workItem.sourceDownloadSeconds = Add-OptionalSeconds -Current $workItem.sourceDownloadSeconds -Value $sourceDownloadSeconds
                    }
                    if (-not $jobResult -or $jobResult.exitCode -ne 0) {
                        Write-Warning "Full-source prefetch did not complete for $($workItem.exerciseName); continuing with bake fallback downloads."
                    }
                    if ($downloadKind -eq "primary") {
                        Add-SchedulerTimelineItemEvent -WorkItem $workItem -ReadyReason "discovered" -MarkEnqueued
                        $pendingBakeItems.Enqueue($workItem)
                        if ($workItem.hasFallbackSourceDownloads) {
                            $pendingFallbackSourceDownloadItems.Enqueue($workItem)
                        }
                    }
                } elseif ($bakeJobIds -contains $job.Id) {
                    if ($job.PSObject.Properties.Name -contains "IsStagedWave" -and $job.IsStagedWave) {
                        $waveResult = $null
                        try {
                            $received = @(Receive-Job -Job $job -Wait -ErrorAction Stop)
                            if ($received.Count -gt 0) {
                                $waveResult = $received[-1]
                            }
                        } catch {
                            Write-Warning "Staged movement wave waiter failed; checking its retained service response. $($_.Exception.Message)"
                        } finally {
                            Remove-Job -Job $job -Force
                        }
                        if ($waveResult -and $waveResult.exitCode -eq 0 -and -not $waveResult.report -and $waveResult.reportPath -and (Test-Path -LiteralPath $waveResult.reportPath)) {
                            try {
                                $loadedReport = Get-Content -LiteralPath $waveResult.reportPath -Raw -ErrorAction Stop | ConvertFrom-ReconstructionJson -ErrorAction Stop
                                if ($loadedReport.waveId -ne $job.WaveId) {
                                    $waveResult.exitCode = $StagedWaveAmbiguousRecoveryExitCode
                                    $waveResult.serviceStatus = $StagedWaveAmbiguousRecoveryStatus
                                    $waveResult.error = "Staged report has an unexpected wave identity. Inspect the retained wave workspace before retrying."
                                } else {
                                    $waveResult.report = $loadedReport
                                }
                            } catch {
                                $waveResult.exitCode = $StagedWaveAmbiguousRecoveryExitCode
                                $waveResult.serviceStatus = $StagedWaveAmbiguousRecoveryStatus
                                $waveResult.error = "Could not load staged report from disk: $($_.Exception.Message)"
                            }
                        }
                        if (-not $waveResult) {
                            # Recover a terminal response if the PowerShell
                            # waiter itself failed after the service completed.
                            # If ownership cannot be resolved, do not let the
                            # legacy lane replay a request that may still be
                            # using the same exercise workspace.
                            $requestIdForRecovery = Get-ObjectProperty -Object $job -Name "RequestId"
                            $recoveryResultPath = if ($requestIdForRecovery) {
                                Join-Path (Join-Path $script:StagedWaveServiceQueueRoot "results") "$requestIdForRecovery.json"
                            } else { $null }
                            $consumedResultPath = if ($requestIdForRecovery) {
                                Join-Path (Join-Path $script:StagedWaveServiceQueueRoot "consumed") "$requestIdForRecovery.json"
                            } else { $null }
                            if ($recoveryResultPath -and -not (Test-Path -LiteralPath $recoveryResultPath) -and
                                (Test-Path -LiteralPath $consumedResultPath)) {
                                $recoveryResultPath = $consumedResultPath
                            }
                            $recoveryError = "Staged-wave waiter ended without a terminal response. Inspect the retained request and wave workspace before retrying."
                            if ($recoveryResultPath -and (Test-Path -LiteralPath $recoveryResultPath)) {
                                try {
                                    $serviceResult = Get-Content -LiteralPath $recoveryResultPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                                    if ($serviceResult.requestId -eq $requestIdForRecovery -and $serviceResult.waveId -eq $job.WaveId) {
                                        $recoveredReport = $null
                                        $recoveredExitCode = [int]$serviceResult.exitCode
                                        $recoveredStatus = [string]$serviceResult.status
                                        if ($recoveredExitCode -eq 0) {
                                            $recoveredReportPath = Join-Path $job.WaveWorkspace "staged_wave_report.json"
                                            if (Test-Path -LiteralPath $recoveredReportPath) {
                                                $recoveredReport = Get-Content -LiteralPath $recoveredReportPath -Raw -ErrorAction Stop | ConvertFrom-ReconstructionJson -ErrorAction Stop
                                                if ($recoveredReport.waveId -ne $job.WaveId) {
                                                    $recoveredReport = $null
                                                    $recoveredStatus = $StagedWaveAmbiguousRecoveryStatus
                                                    $recoveredExitCode = $StagedWaveAmbiguousRecoveryExitCode
                                                    $recoveryError = "Recovered staged report has an unexpected wave identity. Inspect the retained wave workspace before retrying."
                                                }
                                            } else {
                                                $recoveredStatus = $StagedWaveAmbiguousRecoveryStatus
                                                $recoveredExitCode = $StagedWaveAmbiguousRecoveryExitCode
                                                $recoveryError = "Staged-wave service completed without a report file. Inspect the retained wave workspace before retrying."
                                            }
                                        } elseif ($recoveredStatus -eq $StagedWaveAmbiguousRecoveryStatus) {
                                            $recoveredExitCode = $StagedWaveAmbiguousRecoveryExitCode
                                        }
                                        $waveResult = [pscustomobject]@{
                                            exitCode = $recoveredExitCode
                                            stage = "staged_wave"
                                            elapsedSeconds = 0.0
                                            reportPath = Join-Path $job.WaveWorkspace "staged_wave_report.json"
                                            report = $recoveredReport
                                            serviceStatus = $recoveredStatus
                                            logPath = Join-Path $job.WaveWorkspace "wave.log"
                                            error = if ($serviceResult.error) { [string]$serviceResult.error } else { $recoveryError }
                                        }
                                        try {
                                            if ($recoveryResultPath -ne $consumedResultPath) {
                                                $consumedDirectory = Join-Path $script:StagedWaveServiceQueueRoot "consumed"
                                                New-Item -ItemType Directory -Force -Path $consumedDirectory | Out-Null
                                                Move-Item -LiteralPath $recoveryResultPath -Destination $consumedResultPath -ErrorAction Stop
                                            }
                                        } catch {}
                                    }
                                } catch {
                                    $recoveryError = "Staged-wave response could not be recovered: $($_.Exception.Message). Inspect the retained request and wave workspace before retrying."
                                }
                            }
                            if (-not $waveResult) {
                                $waveResult = [pscustomobject]@{
                                    exitCode = $StagedWaveAmbiguousRecoveryExitCode
                                    stage = "staged_wave"
                                    elapsedSeconds = 0.0
                                    reportPath = Join-Path $job.WaveWorkspace "staged_wave_report.json"
                                    report = $null
                                    serviceStatus = $StagedWaveAmbiguousRecoveryStatus
                                    logPath = Join-Path $job.WaveWorkspace "wave.log"
                                    error = $recoveryError
                                }
                            }
                        }
                        $waveAmbiguousRecovery = (Get-ObjectProperty -Object $waveResult -Name "serviceStatus") -eq $StagedWaveAmbiguousRecoveryStatus
                        $waveAuthorityFailure = $waveResult -and [string]$waveResult.error -match '^ApprovedSourceReferenceContextError:'
                        # A successful staged coordinator stops the resident
                        # RECONSTRUCTION worker before loading the final-validation VLM.
                        # On an early failure, stop it here before retrying -
                        # unless an overlapping staged batch is still running
                        # and may be mid-generation on that same worker; the
                        # sibling's own quiesce (or the exclusive retry lane
                        # once the pipeline drains) stops it instead. Keep
                        # the supervisor handle in that case so the drain
                        # loop's health check and idle stop still own the
                        # container rather than orphaning it.
                        $siblingStagedWaveRunning = @($bakeRunningJobs | Where-Object {
                            $_.Id -ne $job.Id -and
                            $_.PSObject.Properties.Name -contains "IsStagedWave" -and $_.IsStagedWave
                        }).Count -gt 0
                        if (-not $waveAmbiguousRecovery -and (-not $waveResult -or $waveResult.exitCode -ne 0)) {
                            if ($siblingStagedWaveRunning) {
                                Write-Host "Motion extractor left for the overlapping staged batch; that batch stops it before its validation phase."
                            } else {
                                Stop-GvhmrWarmWorker -Worker $warmGvhmrWorkerInstance
                            }
                        }
                        # Keep the supervisor handle until physical shutdown is
                        # confirmed. A successful wave may skip VLM review and
                        # leave both split workers resident for final cleanup.
                        if ((Test-MotionRunCancelRequested) -or ($waveResult -and [int]$waveResult.exitCode -eq 130)) {
                            Exit-IfMotionRunInterrupted -ExitCode 130
                        }
                        if ($waveResult -and $waveResult.exitCode -eq 75) {
                            Write-Host "Movement generation stopped: insufficient free storage. Free space and resume."
                            exit 75
                        }
                        $waveStates = @{}
                        $isolatedSourceStates = $null
                        if ($waveAmbiguousRecovery -and $interruptedBatch) {
                            $isolatedSourceStates = $interruptedBatch[$job.RequestId]
                        }
                        if ($isolatedSourceStates) {
                            $waveStates = $isolatedSourceStates
                        } elseif ($waveAmbiguousRecovery) {
                            foreach ($waveItem in @($job.WorkItems)) {
                                $waveStates["$($waveItem.exerciseId)"] = @{
                                    retryDisposition = "operator_inspection"
                                    recoveryError = $waveResult.error
                                }
                            }
                        } elseif ($waveAuthorityFailure) {
                            foreach ($waveItem in @($job.WorkItems)) {
                                $waveStates["$($waveItem.exerciseId)"] = @{
                                    retryDisposition = "source_reference_authority_failure"
                                    recoveryError = $waveResult.error
                                }
                            }
                        } elseif ($waveResult -and $waveResult.report -and $waveResult.report.items) {
                            foreach ($waveState in @($waveResult.report.items)) {
                                $waveStates["$($waveState.exerciseId)"] = $waveState
                            }
                        }
                        foreach ($waveItem in @($job.WorkItems)) {
                            if ($job.PSObject.Properties.Name -contains 'CompletedExerciseIds' -and
                                $job.CompletedExerciseIds.ContainsKey("$($waveItem.exerciseId)")) { continue }
                            $waveState = $waveStates["$($waveItem.exerciseId)"]
                            $sourceState = Get-ObjectProperty -Object $waveState -Name 'source'
                            $sourceAttempts = Get-ObjectProperty -Object $sourceState -Name 'attempts'
                            if ($null -ne $sourceAttempts -and @($sourceAttempts).Count -gt 0) {
                                $waveItem | Add-Member -Force -NotePropertyName SourceWorkTurns -NotePropertyValue ([int]$waveItem.SourceWorkTurns + 1)
                            }
                            # A dispatched staged wave is one real bake attempt
                            # even when it exits without returning an item state.
                            $waveItem.bakeAttemptCount = [int]$waveItem.bakeAttemptCount + 1
                            $reuseStagedResult = (
                                $waveResult -and
                                $waveResult.exitCode -eq 0 -and
                                $waveState -and
                                "$($waveState.status)" -eq "completed"
                            )
                            if ($waveState -and $waveState.retryDisposition -eq "operator_inspection") {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $workspaceForInspection = if ($job.WaveWorkspace) { $job.WaveWorkspace } else { $waveItem.bakeWorkspace }
                                $inspectionMessage = "Staged-wave completion is ambiguous after service recovery. Inspect retained workspace '$workspaceForInspection' before resuming; this exercise was not retried automatically. $($waveState.recoveryError)"
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary `
                                    -WorkItem $waveItem `
                                    -Status "needs_operator_inspection" `
                                    -ErrorMessage $inspectionMessage `
                                    -Stage "staged_wave_recovery" `
                                    -ExitCode $StagedWaveAmbiguousRecoveryExitCode
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Host ("Needs inspection: {0}. {1}" -f $waveItem.exerciseName, $inspectionMessage)
                            } elseif ($waveState -and $waveState.retryDisposition -eq "source_reference_authority_failure") {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $authorityMessage = "Approved source-reference preflight failed; no individual source/model fallback was attempted. $($waveState.recoveryError)"
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary `
                                    -WorkItem $waveItem `
                                    -Status "needs_operator_inspection" `
                                    -ErrorMessage $authorityMessage `
                                    -Stage "source_reference_authority" `
                                    -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Warning ("Source-reference authority blocked {0}; retained workspace: {1}" -f $waveItem.exerciseName, $job.WaveWorkspace)
                            } elseif ($reuseStagedResult) {
                                Add-StagedWaveTimelineOutcome -WorkItem $waveItem -WaveState $waveState
                                $pendingCompletionItems.Enqueue($waveItem)
                            } elseif ($waveState -and (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -in @('retry_processing', 'repair_evidence')) {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $repairEvidence = (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'repair_evidence'
                                $localRepairMessage = if ($repairEvidence) {
                                    "Required source projection or material support evidence remains unresolved; resume a bounded evidence repair with the retained approved source and reconstruction."
                                } else {
                                    "Local motion or support processing remains unresolved; resume with the retained approved source and reconstruction."
                                }
                                $localRepairStage = if ($repairEvidence) { 'source_evidence_repair' } else { 'motion_processing' }
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "needs_motion_processing" -ErrorMessage $localRepairMessage -Stage $localRepairStage -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                $localRepairLabel = if ($repairEvidence) { 'source evidence repair' } else { 'local processing' }
                                Write-Host ("Needs {0}: {1} - approved source and reconstruction retained for resume." -f $localRepairLabel, $waveItem.exerciseName)
                            } elseif ($waveState -and @(
                                (Get-ObjectProperty -Object (Get-ObjectProperty -Object $waveState -Name 'finalValidation') -Name 'candidateDiagnostics') |
                                    ForEach-Object { $_.reasons }
                            ) -contains 'source_support_contact_evidence_unavailable') {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $supportSummary = New-TerminalExerciseSummary -WorkItem $waveItem -Status "needs_motion_processing" -ErrorMessage "Final support-contact validation failed: source_support_contact_evidence_unavailable. Retain the approved source and reconstruction for local support-evidence repair." -Stage "final_output_validation" -ExitCode 0
                                $reconstructionAttempts = @((Get-ObjectProperty -Object (Get-ObjectProperty -Object $waveState -Name 'reconstruction') -Name 'attempts'))
                                $finalValidation = Get-ObjectProperty -Object $waveState -Name 'finalValidation'
                                $diagnostics = @(Get-ObjectProperty -Object $finalValidation -Name 'candidateDiagnostics')
                                $supportSummary.timings.stagedWaveId = [string]$job.WaveId
                                $supportSummary.timings.stagedWaveElapsedSeconds = [Math]::Round([double]$waveResult.elapsedSeconds, 3)
                                $supportSummary.timings.sourceAttemptCount = @((Get-ObjectProperty -Object (Get-ObjectProperty -Object $waveState -Name 'source') -Name 'attempts')).Count
                                $supportSummary.timings.reconstructionGeneratedCount = @($reconstructionAttempts | Where-Object { $_.status -eq 'prepared' -and $_.cacheStatus -eq 'generated' }).Count
                                $supportSummary.timings.reconstructionSeconds = [Math]::Round((@($reconstructionAttempts | ForEach-Object { [double]$_.elapsedSeconds } | Measure-Object -Sum).Sum), 3)
                                $supportSummary.timings.finalValidationSeconds = [Math]::Round([double]$finalValidation.elapsedSeconds, 3)
                                $supportSummary.timings.finalValidationDiagnosticSeconds = [Math]::Round((@($diagnostics | ForEach-Object { [double]$_.timings.totalSeconds } | Measure-Object -Sum).Sum), 3)
                                $supportSummary.finalValidationRejectionReasons = @($diagnostics | ForEach-Object { $_.reasons } | Select-Object -Unique)
                                $summaryByIndex[$waveItem.index] = $supportSummary
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Host ("Needs local support-evidence repair: {0}; approved source and reconstruction retained." -f $waveItem.exerciseName)
                            } elseif ($waveState -and (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'retry_review') {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $sourceAttempts = @((Get-ObjectProperty -Object (Get-ObjectProperty -Object $waveState -Name 'source') -Name 'attempts'))
                                $supportEvidenceUnresolved = @($sourceAttempts | Where-Object {
                                    $_.status -eq 'needs_source_review' -and
                                    $_.failureOwner -eq 'source_evidence' -and
                                    $_.sourceContactReadiness
                                }).Count -gt 0
                                $reviewError = if ($supportEvidenceUnresolved) {
                                    "The approved exact source cut is retained; support evidence remained incomplete after bounded targeted observation and needs review."
                                } else {
                                    "Review evidence remains incomplete after a bounded retry; the retained source is available for review."
                                }
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "needs_source_review" -ErrorMessage $reviewError -Stage "source_review" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                $reviewMessage = if ($supportEvidenceUnresolved) {
                                    "Needs source evidence review: {0} - exact cut retained after bounded contact observation." -f $waveItem.exerciseName
                                } else {
                                    "Needs review: {0} - review evidence incomplete; resume retained review work." -f $waveItem.exerciseName
                                }
                                Write-Host $reviewMessage
                            } elseif ($waveState -and (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'needs_definition_review') {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $definitionAttempts = @($waveState.source.attempts | Where-Object { $_.status -eq 'needs_definition_review' })
                                $definitionReason = @($definitionAttempts | ForEach-Object { $_.reason }) -join '; '
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "needs_definition_review" -ErrorMessage $definitionReason -Stage "exercise_definition" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Host ("Needs definition review: {0} - clarify the target action before source selection." -f $waveItem.exerciseName)
                            } elseif ($waveState -and (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'repair_contract') {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $contractErrors = @($waveState.source.attempts | Where-Object { $_.status -eq 'blocked_contract' } | ForEach-Object { $_.error })
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "no_selection" -ErrorMessage ($contractErrors -join '; ') -Stage "exercise_contract_invalid" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Host ("Deferred: {0} - contract regeneration failed: {1}. No source retry until the next contract pass." -f $waveItem.exerciseName, ($contractErrors -join '; '))
                            } elseif ($waveState -and (
                                (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'continue_source' -or
                                $waveState.source.failureReason -eq 'source_turn_deferred'
                            )) {
                                $remainingSeconds = if ($DiscoveryTimeBudgetSeconds -gt 0) {
                                    $DiscoveryTimeBudgetSeconds - [double]$waveItem.discoverySeconds
                                } else { 0 }
                                if ($waveState.source.requestAlternateVideo -and $waveItem.stagedCandidateSnapshot -and
                                    -not $waveItem.preparedCandidates -and $waveItem.candidateReviewTargetSuitableCount -eq 1 -and
                                    ($DiscoveryTimeBudgetSeconds -le 0 -or $remainingSeconds -gt 0) -and
                                    (Set-BoundedSourceRecoveryDiscovery -WorkItem $waveItem -WaveState $null `
                                        -CandidateBudget $DiscoveryCandidateBudget -TimeBudgetSeconds $remainingSeconds)) {
                                    $waveItem | Add-Member -Force -NotePropertyName alternateVideoFallback -NotePropertyValue $waveItem.stagedCandidateSnapshot
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "alternate_video_discovery" -MarkEnqueued
                                    $pendingDiscoveryItems.Enqueue($waveItem)
                                } else {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "source_turn_deferred" -MarkEnqueued
                                    $pendingBakeItems.Enqueue($waveItem)
                                    Write-Host ("Continuing source review: {0} - remaining approved-source attempts resume from the saved candidate cursor." -f $waveItem.exerciseName)
                                }
                            } elseif ($waveState -and (
                                (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'source_work_parked' -or
                                ((Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'retry_infrastructure' -and
                                    (Get-ObjectProperty -Object $waveState.source -Name 'noNewWork') -eq $true -and
                                    [string]::IsNullOrWhiteSpace([string](Get-ObjectProperty -Object $waveState.source -Name 'error')))
                            )) {
                                # No actionable retained source input remains. Never re-run the legacy bake. When only the retained
                                # candidate set is exhausted (not the turn budget), different footage may still be discoverable, so
                                # use the remaining bounded discovery allowance before parking.
                                $budgetStopReason = [string](Get-ObjectProperty -Object $waveState.source -Name 'failureReason')
                                $candidateSetExhausted = $budgetStopReason -in @('source_attempt_history_exhausted', 'no_source_candidates_available', 'source_candidates_already_processed')
                                if ($candidateSetExhausted -and -not $waveItem.preparedCandidates -and (Set-BoundedSourceRecoveryDiscovery `
                                    -WorkItem $waveItem `
                                    -WaveState $waveState `
                                    -CandidateBudget $DiscoveryCandidateBudget `
                                    -TimeBudgetSeconds $DiscoveryTimeBudgetSeconds)) {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "bounded_source_discovery_retry" -MarkEnqueued
                                    $pendingDiscoveryItems.Enqueue($waveItem)
                                    Write-Host ("Retained sources exhausted for {0}; discovering different footage with the remaining allowance (exact attempted windows are skipped)." -f $waveItem.exerciseName)
                                } else {
                                Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "needs_source_review" -ErrorMessage ("Source work is parked ($budgetStopReason): no new candidate, evidence or budget is available; retained source/reconstruction work remains resumable and reopens when a dependency changes.") -Stage "source_review" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Write-Host ("Needs source review: {0} - {1}" -f $waveItem.exerciseName, $budgetStopReason)
                                }
                            } elseif ($waveState -and (Get-ObjectProperty -Object $waveState -Name 'retryDisposition') -eq 'next_source') {
                                $nextCandidateKey = Get-ObjectProperty -Object $waveState.source -Name 'nextCandidateKey'
                                if (-not [string]::IsNullOrWhiteSpace([string]$nextCandidateKey)) {
                                    Write-CanonicalSourceTurnCursor `
                                        -WorkItem $waveItem `
                                        -WaveState $waveState `
                                        -Transition 'next_source_candidate'
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "next_source_candidate" -MarkEnqueued
                                    $pendingBakeItems.Enqueue($waveItem)
                                    Write-Host ("Continuing source review: {0} - failed candidate/window skipped; next retained candidate resumes from its cursor." -f $waveItem.exerciseName)
                                } elseif ($waveItem.preparedCandidates) {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                    $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "no_selection" -ErrorMessage "Prepared source candidates exhausted; fixed-source replay does not run live discovery." -Stage "source_or_motion_quality" -ExitCode 0
                                    $completedCount += 1
                                    $bakeCompletedCount += 1
                                    Write-Host ("Fixed-source replay exhausted for {0}; live discovery is disabled for prepared candidates." -f $waveItem.exerciseName)
                                } elseif (Set-BoundedSourceRecoveryDiscovery `
                                    -WorkItem $waveItem `
                                    -WaveState $waveState `
                                    -CandidateBudget $DiscoveryCandidateBudget `
                                    -TimeBudgetSeconds $DiscoveryTimeBudgetSeconds) {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "bounded_source_discovery_retry" -MarkEnqueued
                                    $pendingDiscoveryItems.Enqueue($waveItem)
                                    Write-Host ("Returning {0} to discovery with the remaining per-exercise allowance; exact attempted windows will be skipped." -f $waveItem.exerciseName)
                                } else {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                    $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "no_selection" -ErrorMessage "Retained source candidates or the configured per-exercise discovery allowance were exhausted." -Stage "source_or_motion_quality" -ExitCode 0
                                    $completedCount += 1
                                    $bakeCompletedCount += 1
                                    Write-Host ("Deferred: {0} - bounded source recovery exhausted." -f $waveItem.exerciseName)
                                }
                            } elseif ($continuousItems) {
                                # A legacy fallback takes exclusive ownership of all GPUs.
                                # Retry a terminal service failure once through the same
                                # bounded queues, preserving this item's checkpoint.
                                if (-not $waveItem.stagedInfrastructureRetried) {
                                    $waveItem | Add-Member -Force -NotePropertyName stagedInfrastructureRetried -NotePropertyValue $true
                                    $waveItem | Add-Member -Force -NotePropertyName SourceWorkTurns -NotePropertyValue ([int]$waveItem.SourceWorkTurns + 1)
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -ReadyReason "staged_infrastructure_retry" -MarkEnqueued
                                    $pendingBakeItems.Enqueue($waveItem)
                                } else {
                                    Add-SchedulerTimelineItemEvent -WorkItem $waveItem -FinalStatus "failed"
                                    $summaryByIndex[$waveItem.index] = New-TerminalExerciseSummary -WorkItem $waveItem -Status "failed" -ErrorMessage "Staged request failed again. Retained inputs are available for resume. $($waveResult.error)" -Stage "staged_wave" -ExitCode 1
                                    $completedCount += 1
                                    $bakeCompletedCount += 1
                                }
                            } else {
                                $pendingLegacyBakeItems.Enqueue($waveItem)
                            }
                            if ($waveState -and $summaryByIndex.ContainsKey($waveItem.index)) {
                                Add-StagedWaveSummaryTimings `
                                    -Summary $summaryByIndex[$waveItem.index] `
                                    -WaveState $waveState `
                                    -WaveResult $waveResult `
                                    -WaveId ([string]$job.WaveId)
                            }
                        }
                        if ($isolatedSourceStates) {
                            Write-Warning "Source deadline isolated. Only deferred turns and verified extractions can resume. Retained wave workspace: $($job.WaveWorkspace)"
                        } elseif ($waveAmbiguousRecovery) {
                            Write-Warning "Staged-wave completion is ambiguous; affected exercises were routed for operator inspection without retry. $($waveResult.error) Retained wave workspace: $($job.WaveWorkspace)"
                        } elseif ($waveAuthorityFailure) {
                            Write-Warning "Approved source-reference preflight failed; individual fallback was suppressed. $($waveResult.error)"
                        } elseif (-not $waveResult -or $waveResult.exitCode -ne 0) {
                            $waveLog = if ($waveResult) { $waveResult.logPath } else { "the staged-wave log" }
                            $waveExitCode = if ($waveResult) { "$($waveResult.exitCode)" } else { "unavailable" }
                            $waveError = if ($waveResult) { "$($waveResult.error)" } else { "waiter returned no result" }
                            Write-Warning "Staged movement wave did not finish cleanly (exit code $waveExitCode). Details: $waveLog. $waveError"
                        }
                        Write-ProgressCheckpoint
                        if ($waveAmbiguousRecovery) {
                            $warmWorkerStopped = [bool](Stop-GvhmrWarmWorker -Worker $warmGvhmrWorkerInstance)
                            $llamaServerStopped = [bool](Stop-SharedLlamaServer -Server $sharedLlamaServerInstance)
                            if (-not $warmWorkerStopped -or -not $llamaServerStopped) {
                                throw "A staged-wave request became ambiguous after its hard deadline, and owned model shutdown could not be confirmed. The library run is stopping with workspace ownership evidence preserved. Inspect '$($job.WaveWorkspace)' before resuming."
                            }
                            $warmGvhmrWorkerInstance = $null
                            $sharedLlamaServerInstance = $null
                            if (-not $isolatedSourceStates) {
                                throw "A staged-wave request exceeded its hard deadline. The affected wave is retained for inspection and the full library run stopped before any automatic GPU retry. Inspect '$($job.WaveWorkspace)' before resuming."
                            }
                            $sharedLlamaServerRestartRequired = $true
                        }
                    } else {
                        $bakeSummary = Complete-BakeJob -Job $job
                        if ("$($bakeSummary.status)" -eq "retry_pending") {
                            # Put the exercise at the back of the queue after one
                            # unsuccessful candidate. This preserves evidence-
                            # exhaustion semantics without allowing one hard
                            # exercise to starve every other staged fallback.
                            $retryWorkItem = $bakeSummary.workItem
                            if ($retryWorkItem.preparedCandidates) {
                                $summaryByIndex[$retryWorkItem.index] = New-TerminalExerciseSummary -WorkItem $retryWorkItem -Status "no_selection" -ErrorMessage "Prepared candidate did not produce a validated movement; fixed-source replay is exhausted." -Stage "bake" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Add-SchedulerTimelineItemEvent -WorkItem $retryWorkItem -FinalStatus "failed"
                                Write-Host ("Fixed-source replay exhausted for {0}; live discovery is disabled for prepared candidates." -f $retryWorkItem.exerciseName)
                                Write-ProgressCheckpoint
                                continue
                            }
                            $retryPassCount = if ($retryWorkItem.PSObject.Properties.Name -contains "individualRetryPassCount") {
                                [int]$retryWorkItem.individualRetryPassCount + 1
                            } else {
                                1
                            }
                            $retryWorkItem | Add-Member -NotePropertyName individualRetryPassCount -NotePropertyValue $retryPassCount -Force
                            $bounded = $DiscoveryCandidateBudget -gt 0 -or $DiscoveryTimeBudgetSeconds -gt 0
                            $decision = Get-BakeFailureDecision -WorkItem $retryWorkItem
                            $failureHeadline = $decision.headline
                            $canRecover = -not $bounded
                            if ($bounded -and $retryPassCount -eq 1 -and $decision.recover) {
                                # Keep exclusion lookup bound to the original discovery inputs,
                                # even when the remaining candidate allowance changes the hash.
                                $retryWorkItem | Add-Member -NotePropertyName snapshotArgumentsSha256 -NotePropertyValue $retryWorkItem.discoveryArgumentsSha256 -Force
                                $canRecover = Set-BoundedSourceRecoveryDiscovery -WorkItem $retryWorkItem -WaveState $null -CandidateBudget $DiscoveryCandidateBudget -TimeBudgetSeconds $DiscoveryTimeBudgetSeconds
                            }
                            if (-not $canRecover) {
                                if (-not $failureHeadline) { $failureHeadline = "No validated movement; source recovery exhausted." }
                                $summaryByIndex[$retryWorkItem.index] = New-TerminalExerciseSummary -WorkItem $retryWorkItem -Status "no_selection" -ErrorMessage $failureHeadline -Stage "bake" -ExitCode 0
                                $completedCount += 1
                                $bakeCompletedCount += 1
                                Add-SchedulerTimelineItemEvent -WorkItem $retryWorkItem -FinalStatus "failed"
                                Write-Host ("No selection: {0} - {1}" -f $retryWorkItem.exerciseName, $failureHeadline)
                            } else {
                                $pendingLegacyBakeItems.Enqueue($retryWorkItem)
                            }
                        } else {
                            Write-BakeOutcome -WorkItem $job.WorkItem -Summary $bakeSummary
                            $summaryByIndex[$job.WorkItem.index] = $bakeSummary
                            $completedCount += 1
                            $bakeCompletedCount += 1
                            if ("$($bakeSummary.status)" -eq "completed") {
                                Add-SchedulerTimelineItemEvent -WorkItem $job.WorkItem -MarkAccepted -FinalStatus "materialized"
                            } elseif ("$($bakeSummary.status)" -eq "needs_manual_review") {
                                Add-SchedulerTimelineItemEvent -WorkItem $job.WorkItem -FinalStatus "needs_manual_review"
                            } else {
                                Add-SchedulerTimelineItemEvent -WorkItem $job.WorkItem -FinalStatus "failed"
                            }
                        }
                        Write-ProgressCheckpoint
                    }
                }
            }
            $finishedJobIds = @($finishedJobs | ForEach-Object { $_.Id })
            $prefetchRunningJobs = @($prefetchRunningJobs | Where-Object { $_.Id -notin $finishedJobIds })
            $discoveryRunningJobs = @($discoveryRunningJobs | Where-Object { $_.Id -notin $finishedJobIds })
            $sourceDownloadRunningJobs = @($sourceDownloadRunningJobs | Where-Object { $_.Id -notin $finishedJobIds })
            $bakeRunningJobs = @($bakeRunningJobs | Where-Object { $_.Id -notin $finishedJobIds })
            Write-ProgressCheckpoint
        }
        if (-not (Test-MotionRunCancelRequested)) {
            Assert-MotionRuntimeHealthy
            $schedulerCompleted = $true
        }
    } finally {
        $stagedWaveShutdownConfirmed = $true
        if (Test-MotionRunCancelRequested) {
            Write-Host "Stopping background jobs and the motion extractor..." -ForegroundColor Yellow
            foreach ($job in @($prefetchRunningJobs + $discoveryRunningJobs + $sourceDownloadRunningJobs + $bakeRunningJobs)) {
                if ($null -ne $job) {
                    Stop-Job -Job $job -ErrorAction SilentlyContinue
                    Remove-Job -Job $job -Force -ErrorAction SilentlyContinue
                }
            }
            $stagedWaveShutdownConfirmed = [bool](Stop-StagedBakeQueueService -Cancel)
        } elseif (-not $schedulerCompleted) {
            foreach ($job in @($bakeRunningJobs | Where-Object { $_.IsStagedCompletion })) {
                Stop-Job -Job $job -ErrorAction SilentlyContinue
                Remove-Job -Job $job -Force -ErrorAction SilentlyContinue
            }
            # Fatal errors and `exit` paths both run this finally. Cancel any
            # active wave before releasing the model services it may depend on.
            $stagedWaveShutdownConfirmed = [bool](Stop-StagedBakeQueueService -RunFailure)
        } else {
            # The scheduler finalizer owns the normal end-of-run shutdown. The
            # outer finally below is only a fallback for failures before this
            # finalizer is reached.
            $stagedWaveShutdownConfirmed = [bool](Stop-StagedBakeQueueService -RunComplete)
        }
        if ($stagedWaveShutdownConfirmed) {
            $null = Stop-MotionModelServicesAfterStagedWorker `
                -StagedWaveShutdownConfirmed $stagedWaveShutdownConfirmed `
                -WarmGvhmrWorker $warmGvhmrWorkerInstance `
                -SharedLlamaServer $sharedLlamaServerInstance
            $warmGvhmrWorkerInstance = $null
            $sharedLlamaServerInstance = $null
        } else {
            $script:MotionServiceShutdownUnconfirmed = $true
            $remainingService = Get-StagedBakeQueueServiceState -QueueRoot $script:StagedWaveServiceQueueRoot
            if ($remainingService.matchingProcess) {
                $runtimeOwner = [ordered]@{
                    kind = "process"
                    pid = [int]$remainingService.state.pid
                    processIdentity = [int64]$remainingService.state.processIdentity
                    service = "staged_wave_service"
                }
            } else {
                # Preserve same-workspace exclusion even when the worker's
                # process identity cannot be read; a later owner must fail
                # closed until it can resolve the retained service state.
                $runtimeOwner = [ordered]@{
                    kind = "unknown"
                    service = "staged_wave_service"
                }
            }
            Write-MotionWorkspaceLeaseOwner `
                -Lease $script:MotionWorkspaceLease `
                -RuntimeOwner $runtimeOwner `
                -ServiceState "staged_wave_shutdown_unconfirmed"
            Write-Warning "The staged-wave worker did not stop; keeping shared model services alive and preserving workspace ownership evidence."
        }
    }
}

if (Test-MotionRunCancelRequested) {
    exit 130
}

$summaryItems = @()
for ($index = 0; $index -lt $workItems.Count; $index += 1) {
    $summaryItems += $summaryByIndex[$index]
}

$summary = [ordered]@{
    schemaVersion = 2
    runId = $movementRunId
    libraryRunId = if ([string]::IsNullOrWhiteSpace($LibraryRunId)) { $null } else { $LibraryRunId }
    outcome = "running"
    startedAtUtc = $movementRunStartedAtUtc
    completedAtUtc = $null
    stoppedAtUtc = $null
    failedAtUtc = $null
    inputIdentitySha256 = $inputIdentitySha256
    approvedDefinitionsSha256 = $definitionsInputSha256
    effectiveDefinitionPlanSha256 = $effectiveWorkoutPlanInputSha256
    generatedAt = (Get-Date).ToUniversalTime().ToString("o")
    motionSourceIdentity = $script:MotionSourceIdentity
    stageResumeDisabledForSourceIdentityMismatch = $false
    motionProcessingResumeDisabledForSourceIdentityMismatch = ($priorRunStateExists -and -not $script:MotionSourceIdentityMatchesPriorRun)
    motionProcessingResumeDisabled = [bool]$DisableMotionProcessingResume
    sourceWorkoutPlanPath = $resolvedWorkoutPlanJson
    sourceReferenceMappingPath = $persistedMappingPath
    sourceReferenceMappingSha256 = $sourceReferenceMappingSha256
    equipmentJsonPath = if ([string]::IsNullOrWhiteSpace($EquipmentJson)) { $null } else { $EquipmentJson }
    workspaceRoot = $resolvedWorkspaceRoot
    sourceOutcomeIndexPath = $resolvedSourceOutcomeIndexJson
    excludeCandidatesFromWorkspaceRoots = $resolvedExcludeCandidatesFromWorkspaceRoot
    excludeYoutubeCandidateJsonPaths = $resolvedExcludeYoutubeCandidatesJson
    excludeYoutubeVideoIds = @($ExcludeYoutubeVideoId | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    excludeYoutubeUrls = @($ExcludeYoutubeUrl | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    exerciseListJsonPath = $exerciseListPath
    processingOrder = "pipelined_discovery_source_download_and_bake"
    stagedWaveWorkerMode = if (-not $stagedWavesEnabled) { "disabled" } elseif ($effectiveMaxConcurrentStagedWaves -gt 1) { "workspace_scoped_persistent_cpu_overlap_queue" } else { "workspace_scoped_persistent_serial_queue" }
    speedProfile = $SpeedProfile
    exerciseWorkers = $ExerciseWorkers
    discoveryWorkers = $resolvedDiscoveryWorkers
    bakeWorkers = $resolvedBakeWorkers
    completionWorkers = $completionWorkerLimit
    outputTimeoutSeconds = $OutputTimeoutSeconds
    stagedWaveSize = $StagedWaveSize
    stagedWavesEnabled = $stagedWavesEnabled
    maxConcurrentStagedWaves = $effectiveMaxConcurrentStagedWaves
    continuousItems = $continuousItems
    stagedRequestLimit = $stagedRequestLimit
    stagedDownstreamLimit = $stagedDownstreamLimit
    runningStagedWaveCountHighWater = $runningStagedWaveHighWater
    candidateWorkers = $CandidateWorkers
    maxReconstructionCandidateAttempts = $MaxReconstructionCandidateAttempts
    exerciseMotionContractPrefetch = $contractPrefetchSummary
    parallelism = [ordered]@{
        cpuPrefetchDuringBake = [bool]$CpuPrefetchDuringBake
    prefetchWorkers = $PrefetchWorkers
    prefetchQueueDepth = $PrefetchQueueDepth
    sourceDownloadWorkers = $SourceDownloadWorkers
    sourceDownloadCandidates = $SourceDownloadCandidates
        llamaCppParallel = $LlamaCppParallel
        llamaCppThreadsHttp = $LlamaCppThreadsHttp
        activeDiscoveryWorkerBudget = $activeDiscoveryWorkerBudget
        visionDownloadWorkers = $VisionDownloadWorkers
        discoveryVisionLlmWorkers = $resolvedDiscoveryVisionLlmWorkers
        requestedVisionLlmWorkers = if ($visionLlmWorkersExplicit) { $VisionLlmWorkers } else { $null }
        posePrefilterWorkers = $PosePrefilterWorkers
        semanticGateLlmWorkers = $SemanticGateLlmWorkers
        segmentClassificationWorkers = $SegmentClassificationWorkers
        reviewLlmWorkers = $ReviewLlmWorkers
        gpuDiscoveryStages = $gpuDiscoveryStages
        globalGpuLockEnabled = $globalGpuLockEnabled
        gpuDiscoveryBakeOverlap = $effectiveGpuDiscoveryBakeOverlap
        defaultDiscoveryWorkerCap = $defaultDiscoveryWorkerCap
    }
    llamaCppRuntime = [ordered]@{
        visualModel = $LlamaCppModel
        visualMmproj = $LlamaCppMmproj
        mtpModel = if ([string]::IsNullOrWhiteSpace($LlamaCppMtpModel)) { $null } else { $LlamaCppMtpModel }
        specDraftNMax = $LlamaCppSpecDraftNMax
        textModel = $TextLlamaCppModel
        textMmproj = if ([string]::IsNullOrWhiteSpace($TextLlamaCppMmproj)) { $null } else { $TextLlamaCppMmproj }
        ctxSize = $LlamaCppCtxSize
        fitCtx = $LlamaCppFitCtx
        batchSize = $LlamaCppBatchSize
        ubatchSize = $LlamaCppUBatchSize
        imageMinTokens = $LlamaCppImageMinTokens
        discoveryImageMinTokens = $discoveryTokenFloor
        imageMaxTokens = $LlamaCppImageMaxTokens
        mtmdBatchMaxTokens = $LlamaCppMtmdBatchMaxTokens
    }
    sharedLlamaServerEnabled = $effectiveSharedLlamaServer
    sharedLlamaServerSessionDir = $resolvedSharedLlamaServerSessionDir
    warmGvhmrWorkerEnabled = $effectiveWarmGvhmrWorker
    gvhmrStageSplitEnabled = $effectiveGvhmrStageSplit
    gvhmrWorkerSessionDir = $resolvedGvhmrWorkerSessionDir
    gvhmrWorkerMountRoot = if ($effectiveWarmGvhmrWorker) { $resolvedWorkspaceRoot } else { $null }
    effectiveCandidateBudget = [ordered]@{
        maxCandidates = $MaxCandidates
        discoveryCandidateBudget = $DiscoveryCandidateBudget
        discoveryTimeBudgetSeconds = $DiscoveryTimeBudgetSeconds
        candidateReviewBatchSize = $CandidateReviewBatchSize
        candidateReviewTargetSuitableCount = $CandidateReviewTargetSuitableCount
        maxCandidateReviewTargetSuitableCount = $resolvedMaxCandidateReviewTargetSuitableCount
        visionCandidatesPerExercise = $VisionCandidatesPerExercise
        posePrefilterCandidatesPerExercise = $PosePrefilterCandidatesPerExercise
        fallbackCandidates = $FallbackCandidates
        maxFinalOutputRejections = $MaxFinalOutputRejections
    }
    maxSelectedResults = $MaxSelectedResults
    totalExerciseCount = $workItems.Count
    terminalExerciseCount = $summaryItems.Count
    successfulExerciseCount = @($summaryItems | Where-Object status -eq "completed").Count
    unsuccessfulExerciseCount = @($summaryItems | Where-Object status -ne "completed").Count
    pendingExerciseCount = [Math]::Max(0, $workItems.Count - $summaryItems.Count)
    exercises = $summaryItems
}
Write-JsonAtomically -Path $summaryPath -Value $summary

Write-Host "Workout plan JSON: $resolvedWorkoutPlanJson"
Write-Host "Workout-plan exercises JSON: $exerciseListPath"
Write-Host "Summary JSON: $summaryPath"

# Finish the single incremental writer before the optional final package.
Update-IncrementalMobilePackage -SuccessfulCount $summary.successfulExerciseCount -Drain
$script:PackageExportClosed = $true
if (-not [string]::IsNullOrWhiteSpace($MobilePackageOutputJson)) {
    $incompleteExercises = @(
        $summaryItems | Where-Object {
            $_.status -ne "completed" -or
            [string]::IsNullOrWhiteSpace([string]$_.selectedWearSkeletonPath) -or
            -not (Test-Path -LiteralPath ([string]$_.selectedWearSkeletonPath))
        }
    )
    if ($incompleteExercises.Count -gt 0) {
        $incompleteExerciseNames = @(
            $incompleteExercises | ForEach-Object { $_.exerciseName }
        ) -join ", "
        throw "Mobile package was not created because these requested exercises are incomplete: $incompleteExerciseNames"
    }

    $mobilePackageBuilder = Join-Path $PSScriptRoot "build_workout_plan_movement_package.ps1"
    if (-not (Test-Path -LiteralPath $mobilePackageBuilder)) {
        throw "Mobile package builder not found: $mobilePackageBuilder"
    }
    $resolvedRequestedMobilePackageOutputJson = [System.IO.Path]::GetFullPath($MobilePackageOutputJson)
    & $mobilePackageBuilder `
        -WorkoutPlanPackageJson $resolvedWorkoutPlanJson `
        @sourceReferenceBuilderArguments `
        -MotionSummaryJson $summaryPath `
        -OutputJson $resolvedRequestedMobilePackageOutputJson `
        -StrictIdMatch
    if ($LASTEXITCODE -ne 0) {
        throw "Mobile package builder failed with exit code $LASTEXITCODE."
    }
    $resolvedMobilePackageOutputJson = (Resolve-Path -LiteralPath $resolvedRequestedMobilePackageOutputJson).Path
    Write-Host "Mobile workout-plan package: $resolvedMobilePackageOutputJson"
}
$script:MotionRunOutcome = "completed"
} finally {
    $script:PackageExportClosed = $true
    if ($script:IncrementalPackageJob) {
        Stop-Job -Job $script:IncrementalPackageJob -ErrorAction SilentlyContinue
        Remove-Job -Job $script:IncrementalPackageJob -Force -ErrorAction SilentlyContinue
    }
    if (-not $script:MotionServiceShutdownUnconfirmed -and
        ($null -ne $warmGvhmrWorkerInstance -or $null -ne $sharedLlamaServerInstance)) {
        $stagedWorkerStopped = Stop-StagedBakeQueueService -RunComplete
        if ($stagedWorkerStopped) {
            $null = Stop-MotionModelServicesAfterStagedWorker `
                -StagedWaveShutdownConfirmed $true `
                -WarmGvhmrWorker $warmGvhmrWorkerInstance `
                -SharedLlamaServer $sharedLlamaServerInstance
        } else {
            $script:MotionServiceShutdownUnconfirmed = $true
        }
    }
    foreach ($sessionDirectory in @($script:MotionServiceSessionLeases.Keys)) {
        $runtimeState = Release-MotionServiceSessionLease -SessionDirectory $sessionDirectory
        if ($runtimeState -ne "stopped") {
            $script:MotionServiceShutdownUnconfirmed = $true
        }
    }
    $finalOutcome = if (Test-MotionRunCancelRequested) { "stopped" } elseif ($script:MotionRunOutcome -eq "completed") { "completed" } else { "failed" }
    try {
        if (Get-Command Write-RunOutcomeArtifacts -ErrorAction SilentlyContinue) {
            Write-RunOutcomeArtifacts -Outcome $finalOutcome
        } else {
            Write-EarlyMotionRunOutcomeSummary -Outcome $finalOutcome
        }
    } catch { Write-Warning "Could not persist final motion-run status: $($_.Exception.Message)" }
    Release-MotionWorkspaceLease -Lease $script:MotionWorkspaceLease
    $script:MotionWorkspaceLease = $null
    if (Test-MotionRunCancelRequested) {
        if ($script:MotionServiceShutdownUnconfirmed) {
            Write-Warning "Motion run cancellation finished, but worker shutdown is unconfirmed; retained ownership evidence requires inspection."
        } else {
            Write-Host "Motion run stopped." -ForegroundColor Yellow
        }
    }
}
