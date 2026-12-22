#!/usr/bin/env bash
# Print a paste-ready Phase 10 resume prompt and read-only checkout evidence. No model, GPU or test runs.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
py=.venv-linux/bin/python
cat <<'PROMPT'
Resume Phase 10 of the exercise motion generator: exercise_motion_v2, an opt-in rewrite that lives
beside the legacy exercise_motion_pkg. Legacy stays the executable reference and fallback. Read
AGENTS.md, docs/motion_v2/README.md, the per-area specs in docs/motion_v2/*.md and
docs/motion_v2/perf.md. Compare this output with the actual working tree before trusting it.
Phase 10 start is committed locally as 8196c5770 (not pushed); check git status for newer work.
Preserve existing edits, including AGENTS.md. Do not push or
publish. Never weaken validation, lower solver budgets or hardcode exercises.

Design rules: fewest lines consistent with maintainability, low complexity (small pure functions,
few branches and parameters, no thin wrappers), clean architecture. Dependencies point inward to
exercise_motion_v2/contracts.py. Stage packages never import each other or orchestrate. I/O lives
at the edge. tests/motion_v2/test_boundaries.py enforces this. Only stagefactory, clips, package and
__main__ in orchestrate may import stage packages. Legacy is imported only in tests and legacy.py.

Fixed pair: incline press LUxWvGRpwrk source-1 (106 frames) and lateral raise c_54BtU2Cic window 2
full-input (71 frames). Fixtures: tests/fixtures/motion_v2/pair (clips.json, raw, cleaned, wear).
Keep the incline support gap (27/106 frames) and the lateral wrist seam (63.55 mm) visible.

Use .venv-linux/bin/python. Serialize GPU and timed work, one run at a time, load under 10.
Set OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 and CUDA_VISIBLE_DEVICES='' for CPU replays.
1. Batch implementation before checks. Use focused tests and reuse prior geometry and matching reviews.
2. At the combined checkpoint run python -m exercise_motion_v2.orchestrate run --clips-json tests/fixtures/motion_v2/pair/exposures.json --cache-dir <cache> --out-dir <out>
3. Inspect every validation receipt and every candidate. Mixed manifests require one winner per exercise for success without fallback.
4. See docs/exercise_motion_roadmap.md, Phase 10 results, and docs/motion_v2/perf.md before re-timing.
5. Use the legacy Three.js scene for review. The user prioritizes intended technique, alignment, declared symmetry, support, timing, range, asymmetry and loop quality. Pixel parity across fits is diagnostic.
PROMPT
printf '\nCheckout %s\nHEAD %s\n' "$PWD" "$(git rev-parse HEAD)"
git status --short | awk '{print $1}' | sort | uniq -c | sed 's/^/status /'
printf '\nv2 accounting (scripts/count_motion_v2.py)\n'
"$py" scripts/count_motion_v2.py
printf '\nLines by v2 package (non-blank, non-comment)\n'
for d in exercise_motion_v2/*/; do
    printf '%6d %s\n' "$(find "$d" -name '*.py' | xargs cat 2>/dev/null | grep -vc '^\s*\(#\|$\)')" "$d"
done | sort -rn
printf '%6d exercise_motion_v2/render/assets (JS)\n' "$(find exercise_motion_v2 -name '*.js' | xargs cat | wc -l)"
printf '\nLast measured evidence (not a fresh run)\n'
"$py" - <<'PYTHON'
import json
from pathlib import Path

evidence = json.loads(Path("docs/motion_v2/phase10_evidence.json").read_text())
print("Historical comparison before technique initialization")
for row in evidence["combined"]:
    failed = [check["name"] for check in row["failed"]]
    print(row["candidate"], "attempt", row["attempt"], "failed", failed)
for group in ("run1", "exact1", "exactnative1"):
    rows = [v for k, v in evidence["imageComparisons"].items() if k.startswith(group + "/")]
    print(group, sum(r["matches"] for r in rows), "of", sum(r["count"] for r in rows))
print("Measurements including profiles:", len(evidence["timing"]), "max load", max(r["load_max"] for r in evidence["timing"]))
current = json.loads(Path("docs/motion_v2/technique_evidence.json").read_text())
print("Current technique replay, cold and warm hits", current["coldHits"], current["warmHits"], "of", current["stageCount"])
for name, row in current["clips"].items():
    motion = row["movement"]
    print(name, row["checks"], "technique checks passed", row["images"], "captures", row["wearSha256"])
    print("wrist wrap mm", *(round(motion["fitted"][side]["wristWrapMeters"] * 1000, 3) for side in ("left", "right")))
    print("dense alignment max mm", row["denseMirrorMaxMeters"] * 1000)
    print("excursion fidelity", motion["sourceExcursionFidelity"], "foot support", motion["footSupport"])
    print("uncorrected source comparison", motion["observedReferenceFailures"])
    print("warnings", row["warnings"])
PYTHON
cat <<'OPEN'
- Historical image results concern the original viewer, retained legacy inputs and the pre-initialization v2 fits.
- Current playback uses the shared shaded scene. Reproduce with the review command in docs/motion_v2/render.md.
- Keep technique targets separate from observed motion. Investigate the listed source differences and visible gaps.
- Generalization tests use synthetic asymmetry and single-implement controls. No broader real-exercise coverage claimed.
- native.json uses detector registration, visual lateral contact and retained incline spans.
- exposures.json uses upstream foot anchors instead of wear. Direct upstream phase evidence verified on both clips. Incline wear bytes unchanged.
- Batch implementation first. Reuse matching payload reviews and defer costly replays to the combined checkpoint.
- Full discovery, live reconstruction backends and publication remain unverified.
- Timings cover different work. Five paired lateral generation deltas had a +0.091 s median. No migration or savings claim.
OPEN
printf '\nSpecs and logs\n'
ls docs/motion_v2
