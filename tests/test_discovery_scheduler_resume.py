from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("reason,remaining,expected", [
    ("scheduler_yield", 270, True),
    ("time_budget_exhausted", 0, False),
    ("scheduler_yield", 0, False),
    ("candidate_budget_exhausted", 270, False),
])
def test_scheduler_resumes_only_yielded_work_with_remaining_allowance(tmp_path, reason, remaining, expected):
    shell = shutil.which("pwsh")
    if not shell:
        pytest.skip("PowerShell required")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    (tmp_path / "candidates.json").write_text(json.dumps({"exercises": [{"candidateExpansion": {
        "discoveryTurn": {"stopReason": reason, "candidateBudget": 24,
            "reviewedThisTurn": 4, "timeBudgetSeconds": 300, "remainingTimeSeconds": remaining}}}]}))
    script = tmp_path / "check.ps1"
    script.write_text('''
param([string]$Scripts)
$ErrorActionPreference = 'Stop'
. (Join-Path $Scripts 'reconstruction_compat.ps1')
$tokens = $errors = $null
$runner = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $Scripts 'run_exercise_motion_workout_plan.ps1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in 'Get-ArgumentArraySha256', 'Get-DiscoverySemanticArgumentArraySha256', 'Resume-YieldedDiscovery') {
    $function = $runner.Find({ param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    }, $true)
    if (-not $function) { throw "Missing function $name" }
    . ([scriptblock]::Create($function.Extent.Text))
}
$item = [pscustomobject]@{ exerciseCandidatesPath = (Join-Path $PSScriptRoot 'candidates.json');
 discoveryArgumentsSha256 = 'original'; discoverySemanticArgumentsSha256 = 'original'
 discoveryArgs = @('--discovery-candidate-budget', '24', '--discovery-time-budget-seconds', '300') }
$queue = [System.Collections.Generic.Queue[object]]::new()
$resumed = Resume-YieldedDiscovery -WorkItem $item -PendingQueue $queue
@{ resumed = $resumed; queued = $queue.Count; arguments = $item.discoveryArgs
   digest = $item.discoveryArgumentsSha256; semanticDigest = $item.discoverySemanticArgumentsSha256 } | ConvertTo-Json -Compress
''')
    result = subprocess.run(
        [shell, "-NoProfile", "-File", str(script), str(scripts)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["resumed"] is expected
    assert payload["queued"] == int(expected)
    assert payload["arguments"][1::2] == (["20", "270"] if expected else ["24", "300"])

    signature = "\x1f".join(payload["arguments"]).encode()
    assert payload["digest"] == (sha256(signature).hexdigest() if expected else "original")
    assert payload["semanticDigest"] == (
        sha256(b"discovery-semantic-v1\x1f" + signature).hexdigest() if expected else "original"
    )
