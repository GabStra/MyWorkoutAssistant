"""Drive the opt-in bake-and-rank adapter with a stubbed legacy CLI and record which engine ran.

Usage: PYTHONPATH=. python scripts/motion_v2_adapter_check.py <work dir> [<clips.json> ...]
Each clips.json (with contract_path) becomes one prepared candidates manifest.
"""
import json
import sys
from pathlib import Path

from exercise_motion_v2.orchestrate import bake_adapter
from exercise_motion_v2.orchestrate.__main__ import main

REPO = Path(__file__).resolve().parents[1]
CALLS = []
bake_adapter.run_legacy = lambda argv: CALLS.append(list(argv)) or 0


def manifest(clips_json, folder):
    clip = json.loads(Path(clips_json).read_text())[0]
    contract = json.loads((REPO / clip.pop("contract_path")).read_text())
    context = contract.pop("motionContext")
    key = clip.pop("exercise_key")
    for name in bake_adapter.PATH_FIELDS:
        if name in clip:
            clip[name] = str((REPO / clip[name]).resolve())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "candidates.json"
    path.write_text(json.dumps({"exercises": [dict(slug=key, exerciseMotionContract=contract,
                                                   motionContext=context, candidates=[{"v2Clip": clip}])]}))
    return path


def case(label, folder, engine, legacy_args):
    before = len(CALLS)
    workspace = folder / label
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / bake_adapter.SELECTION).write_text('{"engine": "legacy-before"}')
    code = main(["bake-and-rank", "--engine", engine, "--accept-no-visual-review", "--",
                 *legacy_args, "--workspace", str(workspace)])
    receipt = workspace / bake_adapter.ADAPTER_RECEIPT
    print(json.dumps({"case": label, "exit": code, "legacyCalled": len(CALLS) > before,
                      "receipt": json.loads(receipt.read_text()) if receipt.exists() else None,
                      "selectionReplaced": "legacy-before" not in (workspace / bake_adapter.SELECTION).read_text(),
                      "backupKept": (workspace / bake_adapter.LEGACY_BACKUP).exists()}))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    first = manifest(sys.argv[2], root / "input-0")
    case("default-engine", root, "legacy", ["--candidates-json", str(first)])
    case("unsupported-flag", root, "v2", ["--candidates-json", str(first), "--resume"])
    case("missing-candidates", root, "v2", ["--candidates-json", str(root / "absent.json")])
    for index, clips in enumerate(sys.argv[2:]):
        path = manifest(clips, root / f"input-{index}")
        case(f"v2-{index}", root, "v2", ["--candidates-json", str(path)])
        case(f"score-too-high-{index}", root, "v2",
             ["--candidates-json", str(path), "--min-selected-score", "0.99"])
