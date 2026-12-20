$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot '../scripts/run_exercise_motion_workout_plan.ps1'
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($runner, [ref]$null, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in 'Get-ObjectProperty','Get-InterruptedSourceWaveStates') {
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
$result = @{stoppedSourceRequest=@{waveId='wave';requestId='req';deadlineEpoch=50;candidateKey='a:cut'}}
$states = Get-InterruptedSourceWaveStates $job $result
if ($states.a.retryDisposition -ne 'operator_inspection' -or $states.b.retryDisposition -ne 'continue_source' -or
    $states.c.retryDisposition -ne 'continue_source') { throw 'Incorrect source isolation' }
Set-Content -LiteralPath $path -Value 'modified'
if ((Get-InterruptedSourceWaveStates $job $result).b.retryDisposition -ne 'operator_inspection') { throw 'Replayed corrupt extraction' }
$result.stoppedSourceRequest.requestId='other'
if (Get-InterruptedSourceWaveStates $job $result) { throw 'Replayed foreign request' }
if (Get-InterruptedSourceWaveStates $job @{}) { throw 'Replayed ambiguous worker' }
'Source failure isolation passed'
