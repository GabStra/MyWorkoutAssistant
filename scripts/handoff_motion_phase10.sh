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
Preserve existing edits, including AGENTS.md and uncommitted Phase 9 legacy changes. Do not push or
publish. Never weaken validation, lower solver budgets or hardcode exercises.

Design rules: fewest lines consistent with maintainability, low complexity (small pure functions,
few branches and parameters, no thin wrappers), clean architecture. Dependencies point inward to
exercise_motion_v2/contracts.py. Stage packages never import each other or orchestrate. I/O lives
at the edge. tests/motion_v2/test_boundaries.py enforces this. Only stagefactory, clips, package and
__main__ in orchestrate may import stage packages. Legacy is imported only in tests and legacy.py.

Fixed pair: incline press LUxWvGRpwrk source-1 (106 frames) and lateral raise c_54BtU2Cic window 2
full-input (71 frames). Fixtures: tests/fixtures/motion_v2/pair (clips.json, raw, cleaned, wear).
Keep the incline support gap (27/106 frames) and the lateral wrist seam (63.55 mm) visible.

Verification order (serialize timed and GPU work, one run at a time, load average under 10):
1. Per-package tests: pytest tests/motion_v2 -q
2. Chain on both clips (CPU only): python -m exercise_motion_v2.orchestrate run --clips-json
   tests/fixtures/motion_v2/pair/clips.json --cache-dir <dir> --out-dir <dir> (see docs/motion_v2/orchestrate.md)
3. Compare winners, scores, gates and emitted files with legacy; record every failure as it is.
4. Matched cold and warm timing against Phase 8 (96603f7ee) and current legacy, n>=5 alternating,
   budgets in docs/motion_v2/perf.md. Lateral slowdown is unresolved.
5. Front, side and top playback through wrap against the 1,695 Phase 9 images. The v2 viewer
   (render/assets) has never been rendered.
Report measured results, remaining legacy dependencies and replaceable-line claims only with proof.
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
printf '\nKnown open items\n'
cat <<'OPEN'
- Native foot geometry is ported (physics/assets). Floor gates pass in a smoke run (0.47-1.61 mm vs 2 mm) with legacy contact tracks as observed contact; display shell, calibration producers and the heel-pitch solver are unported.
- Fit passes its four gates vs source targets; CPU is load-sensitive (quiet 10.0 s lateral / 11.9 s incline). Not compared like for like with legacy.
- Fit target is the source-cleaned joints, a stand-in for legacy's placement-corrected target.
- v2 viewer never rendered; 1,695-image gate not run. Legacy renderer (~9.2k lines) not replaced.
- Source stage: incline cycle start differs by 2 frames (16 vs 14); 22-26 s per clip in the 80-evaluation fit.
- Chain, cold/warm timing, three-view playback and legacy comparison not yet run.
- discovery edge.py (yt-dlp, ffmpeg, ultralytics) and reconstruct edge (GVHMR, SpinePose) never run.
- Savings claimed so far: 0 legacy lines. Fixtures add ~38 MB.
OPEN
printf '\nSpecs and logs\n'
ls docs/motion_v2
