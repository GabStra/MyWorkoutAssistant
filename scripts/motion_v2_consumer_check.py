"""Run the app's Kotlin reader over v2 outputs, a v2-enriched plan and every equipment family.

Usage: PYTHONPATH=. python scripts/motion_v2_consumer_check.py <dir with v2 outputs> <work dir>
"""
import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from exercise_motion_v2.orchestrate.plan import attach_movements
from exercise_motion_v2.render import equipment as eq

REPO = Path(__file__).resolve().parents[1]


def scenes(base):
    """The base movement with its equipment replaced by each family's part list, held still."""
    still = dict(translation=[0., 1., 0.], quaternionXYZW=[0., 0., 0., 1.])
    grips = {"left_hand": [-.2, 0, 0], "right_hand": [.2, 0, 0]}
    grip_bar = [eq._cylinder((-.2, 0, 0), (.2, 0, 0), .02, "grip")]
    families = {"dumbbell": eq._dumbbell_parts(), "barbell": eq._barbell_parts(.45, .014),
                "rings": eq._ring_parts(.09, .016), "cable": grip_bar}
    for name, parts in families.items():
        payload = copy.deepcopy(base)
        item = dict(kind=name.upper(), contacts=grips, parts=parts, poses=[still])
        if name == "cable":
            item["tetherAnchor"] = [0., 2., .5]
        payload["equipmentConstraints"]["scene"]["objects"] = [item]
        yield name, payload


def main(outputs, work):
    work.mkdir(parents=True, exist_ok=True)
    files = sorted(outputs.glob("*/output-cold/*/wear/skeleton.preview.json"))
    files += sorted(outputs.glob("*/output-cold/**/bundle.json"))
    base = json.loads(next(f for f in files if "hammer" in str(f)).read_text())
    for name, payload in scenes(base):
        path = work / f"family-{name}.json"
        path.write_text(json.dumps(payload))
        files.append(path)
    rows = {f"definition-{i}": {"status": "completed", "skeleton": str(f),
                                "skeletonSha256": hashlib.sha256(f.read_bytes()).hexdigest()}
            for i, f in enumerate(sorted(outputs.glob("*/output-cold/*/wear/skeleton.preview.json")))}
    plan = {"exercises": [{"exerciseDefinitionId": key} for key in rows]}
    enriched, attached = attach_movements(plan, rows, False)
    assert len(attached) == len(rows), "not every definition was attached"
    (work / "plan.json").write_text(json.dumps(enriched))
    files.append(work / "plan.json")
    return subprocess.run([str(REPO / "scripts/motion_v2_reader_check.sh"), *map(str, files)]).returncode


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
