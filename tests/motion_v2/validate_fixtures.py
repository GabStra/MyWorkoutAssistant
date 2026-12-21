"""Small retained-evidence fixtures for validation tests (no dependence on /var/tmp at test time).

`build()` is run by hand once against the retained trees; tests only call `load()` / `load_raw()`.
"""
import json
import sys
from pathlib import Path

import numpy as np

from exercise_motion_v2.contracts import Artifact

DIR = Path(__file__).resolve().parents[1] / "fixtures" / "motion_v2" / "validate"
PAIR, EVIDENCE, RUNS = (Path("/var/tmp/motion7.ozIDzT6p/pair"), Path("/var/tmp/motion9.Bs89STlE/fixed/pair"),
                        Path("/var/tmp/motion7.ozIDzT6p"))
CASES = {
    "incline": ("incline-dumbbell-bench-press-001-luxwvgrpwrk", "skeleton.baked.source-1.adaptive-baseline.json"),
    "lateral": ("dumbbell-lateral-raise-001-c-54btu2cic-window-02-10983-20983",
                "skeleton.baked.full-input.adaptive-baseline.json"),
}
GATE_KEYS = ("passed", "rejectionReasons", "artifactClassGate", "kinematics", "supportGeometry",
             "sourceSupportStationarity", "loopBridge")


def build():
    from exercise_motion_v2.validate import loader
    DIR.mkdir(parents=True, exist_ok=True)
    for case, (folder, baked) in CASES.items():
        art, recorded = loader.load_baked(PAIR / folder / "wear" / baked)
        np.savez_compressed(DIR / f"{case}.npz", joints=art.joints, reference=art.reference, names=list(art.names),
                            parents=list(art.parents), root=art.root, fps=art.fps, cyclic=art.cyclic, floor=art.floor_y)
        gate = loader.load_json(EVIDENCE / case / f"{case}-gate.json")
        winner = loader.load_json(RUNS / f"{case}.winner.json")["ranking"]
        quality = loader.load_json(EVIDENCE / case / "quality.json")
        meta = {"recorded": recorded, "gate": {k: gate[k] for k in GATE_KEYS}, "qualityPose": quality["pose"],
                "families": {k: v["families"] for k, v in quality["dense"].items()},
                "score": winner["score"], "scoreComponents": winner["payload"]["selectionScoreComponents"],
                "warnings": winner["payload"]["materializedWarnings"]}
        (DIR / f"{case}.json").write_text(json.dumps(meta, separators=(",", ":")))
    for name, rel in (("raw", "raw/motion.raw.json"), ("cleaned", "cleaned/motion.cleaned.json")):
        payload = loader.load_json(PAIR / CASES["incline"][0] / rel)
        names = payload["jointNames"]
        joints = np.array([[f["joints"][n] for n in names] for f in payload["frames"]])
        np.savez_compressed(DIR / f"incline_{name}.npz", joints=joints, names=names, fps=payload["fps"])
    legacy = loader.load_json(PAIR / CASES["incline"][0] / "rawgate.json")
    (DIR / "incline_rawgate.json").write_text(json.dumps({"passed": legacy["passed"],
                                                          "rejectionReasons": legacy["rejectionReasons"]}))


def load(case):
    data = np.load(DIR / f"{case}.npz")
    art = Artifact(names=tuple(data["names"]), parents=tuple(int(p) for p in data["parents"]), root=int(data["root"]),
                   fps=float(data["fps"]), cyclic=bool(data["cyclic"]), joints=data["joints"],
                   reference=data["reference"], floor_y=float(data["floor"]))
    return art, json.loads((DIR / f"{case}.json").read_text())


def load_raw(name):
    data = np.load(DIR / f"incline_{name}.npz")
    return data["joints"], tuple(data["names"]), float(data["fps"])


if __name__ == "__main__":
    build()
    print(sorted(p.name for p in DIR.iterdir()), file=sys.stderr)
