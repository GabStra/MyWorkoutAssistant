$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot '../scripts/run_exercise_motion_workout_plan.ps1'
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($runner, [ref]$null, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in 'Get-InterruptedSourceBatchStates','Get-InterruptedSourceWaveStates') {
    $node = $ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name}, $true)
    . ([scriptblock]::Create($node.Extent.Text))
}
$root = Join-Path ([IO.Path]::GetTempPath()) ('source-isolation-' + [guid]::NewGuid().ToString('N'))
$raw = Join-Path $root 'clip/raw/reconstruction'
New-Item -ItemType Directory -Path $raw -Force | Out-Null
$path = Join-Path $raw 'reconstruction_output.pkl'
Set-Content -LiteralPath $path -Value 'retained'
@{nextCandidateKey='b:clip'} | ConvertTo-Json | Set-Content (Join-Path $root 'source_turn_resume.json')
@{payload=@{reconstruction_results_pkl=$path}; outputs=@(@{path=$path;sha256=(Get-FileHash $path).Hash})} |
    ConvertTo-Json -Depth 6 | Set-Content (Join-Path $root 'clip/generation_checkpoint.json')
$pending = @{status='pending'}
$items = @(
    @{exerciseId='a'; sourceActivity=@{candidateKey='a:cut';operationDeadlineEpoch=50}}
    @{exerciseId='b'; status='pending'; source=@{status='prepared';selectedCandidateKey='b:clip'
        attempts=@(@{status='prepared';candidateKey='b:clip';workspaceSlug='clip'})}}
    @{exerciseId='c'; status='retry_required'; retryDisposition='continue_source'
        source=@{deferred=$true;failureReason='source_turn_deferred'}}
)
foreach ($item in $items) {
    $item.workspace=$root
    $item.finalValidation=$pending
    $item.reconstruction=$pending
}
@{schemaVersion=2;waveId='wave';stage='source_validation';items=$items} |
    ConvertTo-Json -Depth 8 | Set-Content (Join-Path $root 'staged_wave_checkpoint.json')
$job = @{WaveWorkspace=$root;RequestId='req';WaveId='wave'
    WorkItems=@($items | ForEach-Object { @{exerciseId=$_.exerciseId; bakeWorkspace=$root} })}
$StagedWaveAmbiguousRecoveryStatus = 'ambiguous_recovery'
function Receive-Job { param($Job, [switch]$Keep) foreach ($entry in $Job) { $entry.Result } }
function Wait-Job { param($Job, $Timeout) }
$receipt = @{waveId='wave';requestId='req';deadlineEpoch=50;candidateKey='a:cut'
    activeRequests=@(@{requestId='req';waveId='wave';checkpointPath=(Join-Path $root 'staged_wave_checkpoint.json')})}
$job.State = 'Completed'
$job.Result = @{serviceStatus='ambiguous_recovery';stoppedSourceRequest=$receipt}
$states = (Get-InterruptedSourceBatchStates @($job)).req
if ($states.a.retryDisposition -ne 'operator_inspection' -or $states.b.retryDisposition -ne 'continue_source' -or
    $states.c.retryDisposition -ne 'continue_source') { throw 'Incorrect source isolation' }

# A sibling can deliver the missing-worker result before the stopping waiter.
$other = Join-Path $root 'sibling'
New-Item -ItemType Directory -Path $other | Out-Null
$sibling = @{WaveWorkspace=$other;RequestId='second';WaveId='other';State='Completed'
    Result=@{serviceStatus='ambiguous_recovery'};WorkItems=@($job.WorkItems[1])}
$receipt.activeRequests += @{requestId='second';waveId='other';checkpointPath=(Join-Path $other 'staged_wave_checkpoint.json')}
$items[1].reconstruction = @{status='prepared';attempts=@(@{status='prepared';candidateKey='b:clip';resultsPath=$path})}
$items[1].finalValidationActivity = @{operation='wait lane'}
@{schemaVersion=2;waveId='other';stage='source_validation';items=@($items[1])} |
    ConvertTo-Json -Depth 8 | Set-Content (Join-Path $other 'staged_wave_checkpoint.json')
@{schemaVersion=2;waveId='wave';stage='generation_and_validation';items=@($items[0],$items[2])} |
    ConvertTo-Json -Depth 8 | Set-Content (Join-Path $root 'staged_wave_checkpoint.json')
$job.WorkItems = @($job.WorkItems[0],$job.WorkItems[2])
$jobs = @($sibling,$job)
$batch = Get-InterruptedSourceBatchStates $jobs
if ($batch.second.b.retryDisposition -ne 'continue_source' -or $batch.req.c.retryDisposition -ne 'continue_source') { throw 'Lost queued work' }
$items[1].finalValidationActivity.operation='bake/fit'
@{schemaVersion=2;waveId='other';stage='source_validation';items=@($items[1])} |
    ConvertTo-Json -Depth 8 | Set-Content (Join-Path $other 'staged_wave_checkpoint.json')
if ((Get-InterruptedSourceBatchStates $jobs).second.b.retryDisposition -ne 'operator_inspection') { throw 'Replayed active fit' }
$items[1].finalValidationActivity.operation='wait lane'
@{schemaVersion=2;waveId='other';stage='source_validation';items=@($items[1])} |
    ConvertTo-Json -Depth 8 | Set-Content (Join-Path $other 'staged_wave_checkpoint.json')
Set-Content -LiteralPath $path -Value 'modified'
if ((Get-InterruptedSourceBatchStates $jobs).second.b.retryDisposition -ne 'operator_inspection') { throw 'Replayed corrupt extraction' }
$receipt.deadlineEpoch=51
if (Get-InterruptedSourceBatchStates $jobs) { throw 'Replayed stale deadline' }
$receipt.deadlineEpoch=50
$receipt.activeRequests[1].requestId='foreign'
if (Get-InterruptedSourceBatchStates $jobs) { throw 'Replayed foreign sibling' }
$receipt.activeRequests[1].requestId='second'
$receipt.requestId='other'
if (Get-InterruptedSourceBatchStates $jobs) { throw 'Replayed foreign request' }
$job.Result.stoppedSourceRequest=$null
if (Get-InterruptedSourceBatchStates $jobs) { throw 'Replayed ambiguous worker' }
'Source failure isolation passed'
