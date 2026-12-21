#!/usr/bin/env bash
# Print a paste-ready prompt and read-only checkout evidence. No model or test runs.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
roadmap=docs/exercise_motion_roadmap.md
base=96603f7ee
cat <<'PROMPT'
Resume Phase 9 of the exercise motion generator. First isolate the lateral
raise slowdown in generation and selection. Read AGENTS.md, the Phase 9 results below, and
docs/motion_map/phase8.md. Compare this evidence with the actual working tree.
Preserve existing edits including AGENTS.md. Do not commit, push or publish.

Use the same retained incline press (LUxWvGRpwrk, source-1) and lateral raise
(c_54BtU2Cic, window 2, full-input) inputs. Compare generation, fit, rendering and selection
separately. Check CPU contention, cold and warm cache hits and peak memory.
Isolate a repeatable cost by comparing only the suspect batch in a private copy.
Do not change deadlines, validation, motion or playback to improve the timing.
Keep the existing incline support gap and lateral wrist seam open.

For further reductions, prioritize duplicate implementations, oversized functions
and shared state, then verified obsolete adapters. Keep independent owners in
parallel, serialize shared writes and timed runs. Measure net lines, statements,
branches and complexity including replacement code. Avoid cosmetic extraction.
Use focused parity checks per batch and expensive verification at the end.
Do not remove historical paths while callers remain. Record results in the roadmap.
PROMPT
printf '\nCheckout %s\nHEAD %s\n' "$PWD" "$(git rev-parse HEAD)"
git status --short
printf '\nLive production diff against Phase 8 (tracked files only)\n'
git diff --shortstat "$base" -- exercise_motion_pkg
sed -n '/^### Phase 9 results$/,/^## Maintaining this roadmap$/ { /^## Maintaining this roadmap$/!p; }' "$roadmap"
receipts=$(sed -n 's/.*`\(\/var\/tmp\/arch9\.[[:alnum:]]*\)`.*/\1/p' "$roadmap" | tail -1)
if [[ -n "$receipts" && -d "$receipts/release/exercise_motion_pkg" ]]; then
    printf '\nLocal receipts at %s\n' "$receipts"
    if diff -qr --exclude=__pycache__ --exclude='*.pyc' exercise_motion_pkg "$receipts/release/exercise_motion_pkg"; then
        echo 'Production tree matches the measured snapshot.'
    else
        echo 'Recheck differences before reusing evidence.'
    fi
    echo 'Read deltas, perf2.log, perf3-*.log, perf4-lateral.log, out.log and browser.log.'
    echo 'Inspect trial, one, report.py and tight.py before reusing the harness in a fresh directory.'
    echo 'The four reverse patches are recovery.patch, wave.patch, fit.patch and source.patch.'
else
    echo 'Local snapshots unavailable. Rebuild controls from Phase 8 and verify inputs before rerunning.'
fi
