#!/usr/bin/env bash
# Read-only local handoff. Never starts a model, solver, renderer or test suite.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
prompt=docs/motion_v2/takeover_prompt.md
plan=docs/motion_v2/progress.md
case "${1:-}" in
    --prompt) cat "$prompt"; exit 0 ;;
    --all) cat "$prompt"; printf '\n'; cat "$plan" ;;
    "") ;;
    *) echo "Usage: bash scripts/handoff_motion_phase10.sh [--prompt|--all]" >&2; exit 2 ;;
esac
export GIT_OPTIONAL_LOCKS=0
printf '\nCheckout %s\n' "$PWD"
git log -1 --format='HEAD %h %s'
git status --short
printf '\nLive plan — %s\n' "$plan"
if [[ ${1:-} != --all ]]; then
    sed -n '3p; /^## [123]\./p; /^\*\*Next action/p' "$plan"
fi
printf '\nPrompt only — bash scripts/handoff_motion_phase10.sh --prompt\n'
py=.venv-linux/bin/python
if [[ ! -x "$py" ]]; then
    echo "Missing $py. Restore the project environment before running motion code." >&2
    exit 1
fi
printf '\nCurrent accounting\n'
"$py" -B scripts/count_motion_v2.py
"$py" -B - <<'PYTHON'
import hashlib
import json
import os
from pathlib import Path

root = Path(os.environ.get("MOTION_V2_RUN_DIR", "/var/tmp/v2-batch.ZgjZgRW7"))
receipt = json.loads(Path("docs/motion_v2/technique_evidence.json").read_text())
print("\nRecorded results only. No tests or reconstruction were run.")
print("Replay", receipt.get("replay", {}))
print("Local run folder", root)
for relative in ("direct.json", "approved.json", "cache", "cold.json", "warm.json",
                 "incline-comparison.png", "diagnose.py", "project.py"):
    print("available" if (root / relative).exists() else "missing", relative)
for name, row in receipt["clips"].items():
    motion = row["movement"]
    print("\n", name, row["sourceKey"], row["source"]["frameCount"], "frames",
          row["checks"], "technique checks passed", row["images"], "captures")
    print("Observed failures", [c["name"] for c in motion["observedReferenceFailures"]])
    print("Wrist wrap mm", *(round(motion["fitted"][s]["wristWrapMeters"] * 1000, 3)
                             for s in ("left", "right")))
    print("Warnings", len(row["warnings"]), [w for w in row["warnings"] if "pads lifted" in w])
    wear = root / "output" / row["sourceKey"] / "wear/skeleton.preview.json"
    review = root / "review" / name
    for path, digest in ((wear, row["wearSha256"]), (review / "images.json", row["imagesSha256"])):
        status = "missing"
        if path.is_file():
            status = "matches receipt" if hashlib.sha256(path.read_bytes()).hexdigest() == digest else "MISMATCH"
        print(status, path)
    page = review / "review.html"
    print("available" if page.is_file() else "missing", page)
    for video in Path("build/exercise_motion").glob("*/work/*/bake/" + row["sourceKey"] + "/input/selected_segment.mp4"):
        print("Source candidate (verify identity)", video)
pair = Path("tests/fixtures/motion_v2/pair/exposures.json")
print("\nPortable input", pair)
for clip in json.loads(pair.read_text()):
    missing = [v for k, v in clip.items() if k.endswith("_path") and not Path(v).is_file()]
    print(clip["exercise_key"], "missing " + str(missing) if missing else "input files present")
print("Local artifacts are optional. Check source identity and individual image hashes before reuse.")
PYTHON
