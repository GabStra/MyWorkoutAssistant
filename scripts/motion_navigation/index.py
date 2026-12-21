"""Refresh a private CodeGraph mirror and a native PowerShell command map."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/motion-navigation"
MIRROR = OUT / "source"
DB = MIRROR / ".codegraph/codegraph.db"
MAP = OUT / "powershell.json"
PATTERNS = ("exercise_motion_pkg/**/*.py", "exercise_motion_pkg/**/*.js",
            "scripts/*motion*", "scripts/*movement*", "scripts/platform_common.ps1",
            "scripts/reconstruction_compat.ps1", "scripts/run_exercise_segment_detection.ps1",
            "scripts/replay_baked_preview.py", "motion-renderer/src/main/**/*.kt",
            "shared/src/main/**/motion/ExerciseMovement*.kt",
            "mobile/src/main/**/*MovementPreview*.kt",
            "wearos/src/main/**/WearSkeletonMotionPreview.kt",
            "wearos/src/main/**/ExerciseAnimationPage.kt")


def inventory():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in PATTERNS for p in sorted(ROOT.glob(pattern))
            if p.suffix in {".py", ".js", ".kt", ".ps1", ".psm1"} and p.is_file()}


def graph(*args):
    return subprocess.check_output(["codegraph", *args], cwd=MIRROR,
                                   env=dict(os.environ, CODEGRAPH_NO_DAEMON="1", CODEGRAPH_TELEMETRY="0"), text=True)


def refresh(files, scripts):
    # Keep retired generated copies outside the graph when a source disappears.
    for folder in {pattern.split("/")[0] for pattern in PATTERNS}:
        for p in (MIRROR / folder).rglob("*"):
            if p.is_file() and str(p.relative_to(MIRROR)) not in files:
                p.rename(Path(tempfile.mkdtemp(dir=OUT, prefix="retired-")) / p.name)
    for name, digest in files.items():
        dest = MIRROR / name
        if not dest.exists() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((ROOT / name).read_bytes())
    print(graph("sync") if DB.exists() else graph("init", "--local-only", "-y"))
    result = subprocess.check_output(
        ["pwsh", "-NoProfile", "-File", Path(__file__).with_name("commands.ps1"), *scripts],
        cwd=ROOT, text=True)
    data = {"hashes": scripts, "commands": json.loads(result)}
    MAP.with_suffix(".tmp").write_text(json.dumps(data, indent=2) + "\n")
    MAP.with_suffix(".tmp").replace(MAP)


def verify(files, scripts):
    if not DB.exists() or not MAP.exists():
        raise SystemExit("Missing index. Run index.py without --check.")
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        indexed = dict(db.execute("SELECT path, content_hash FROM files WHERE errors IS NULL"))
    ps = json.loads(MAP.read_text())
    expected = files | scripts
    actual = indexed | ps["hashes"]
    stale = sorted(k for k in actual.keys() | expected.keys()
                   if actual.get(k) != expected.get(k))
    if stale or indexed != files or ps["hashes"] != scripts:
        raise SystemExit(f"Stale, missing, extra or parse errors: {stale}")
    for target, required in {
        "run_staged_bake_wave_manifest": {("cli.py", "main"), ("staged_wave_service.py", "_execute_wave_request")},
        "SkeletonMotionPreview": {("WearSkeletonMotionPreview.kt", "WearSkeletonMotionPreview"),
                                  ("ExerciseMovementPreviewPage.kt", "ExerciseMovementPreviewPage")},
    }.items():
        callers = json.loads(graph("callers", target, "-j"))["callers"]
        found = {(Path(c["filePath"]).name, c["name"]) for c in callers if "calls" in c["relationships"]}
        if required - found:
            raise SystemExit(f"Check callers of {target}: missing {required - found}")
    if not any(not row["definition"] and row["file"] == "scripts/run_exercise_motion_workout_plan.ps1" and
               row["caller"] == "Start-StagedBakeWaveJob" and
               row["command"] == "Publish-StagedBakeQueueRequest" for row in ps["commands"]):
        raise SystemExit("Check PowerShell queue publisher")
    if inventory() != expected:
        raise SystemExit("Sources changed during indexing. Refresh again.")
    print(f"Verified {len(files)} graph files, {len(scripts)} PowerShell files and five caller edges.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without refreshing")
    args = parser.parse_args()
    OUT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (OUT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        sources = inventory()
        scripts = {k: v for k, v in sources.items() if k.endswith((".ps1", ".psm1"))}
        files = {k: v for k, v in sources.items() if k not in scripts}
        if not args.check:
            refresh(files, scripts)
        verify(files, scripts)
