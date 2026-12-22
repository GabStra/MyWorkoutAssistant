"""Compare legacy and v2 movement skeletons of the same source exposures with one procedure.

Usage: python scripts/motion_v2_differential.py <v2-run-root> (holding pair/ hammer/ rdl/ output-cold)

Each skeleton gets its own static scaled-orthographic camera fitted to the source detector joints,
so neither generator's registration is favoured. It cannot see depth errors.
"""
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
WORK = REPO / "build/exercise_motion/jen2-overlap-o87UitBn/work"
LIMBS = [(f"{s}_{a}", f"{s}_{b}", f"{s}_{c}") for s in ("left", "right")
         for a, b, c in (("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle"))]
JOINTS = sorted({j for limb in LIMBS for j in limb})
# exercise: (run name, candidates file, legacy bake directory glob)
CASES = {
    "incline": ("pair", "/var/tmp/v2-batch.ZgjZgRW7/direct.json", "incline-dumbbell-bench-press/bake/*-luxwvgrpwrk"),
    "lateral": ("pair", "/var/tmp/v2-batch.ZgjZgRW7/direct.json", "dumbbell-lateral-raise/bake/*-10983-20983"),
    "hammer": ("hammer", "/var/tmp/v2-new/hammer2/clips.json", "dumbbell-hammer-curl/bake/*hocyydvlg8k-window-01-6540-9810"),
    "rdl": ("rdl", "/var/tmp/v2-new/rdl/clips.json", "barbell-romanian-deadlift/bake/*ryoqrbeshv4-window-01-5000-8500"),
}
SLUGS = {"incline": "incline-dumbbell-bench-press", "lateral": "dumbbell-lateral-raise",
         "hammer": "dumbbell-hammer-curl", "rdl": "barbell-romanian-deadlift"}


def load(path):
    return json.loads(Path(path).read_text())


def legacy_output(folder):
    """The browser-baked consumer file when legacy got that far, otherwise its pre-bake preview."""
    baked = folder / "wear/skeleton.baked.full-input.adaptive-baseline.json"
    return baked if baked.is_file() else folder / "wear/skeleton.preview.json"


def skeleton(path):
    frames = load(path)["frames"]
    names = sorted(set(JOINTS) | {"pelvis", "neck"})
    points = np.array([[f["joints"][n] for n in names] for f in frames], float)
    times = np.array([f["sourceTimeSec"] for f in frames], float)
    return points, names, times


def observed(registration, times):
    """Detector pixels (T, len(JOINTS), 2) and confidences at the given registration times."""
    pose = registration["pose"]
    size = np.array([pose["imageWidth"], pose["imageHeight"]], float)
    at = np.array([f["sourceTimeSec"] for f in pose["frames"]])
    xy = np.array([[f["joints"].get(j, [0, 0])[:2] for j in JOINTS] for f in pose["frames"]]) * size
    conf = np.array([[f["jointConfidence"].get(j, 0) if j in f["joints"] else 0 for j in JOINTS]
                     for f in pose["frames"]])
    pick = np.abs(at[None] - times[:, None]).argmin(axis=1)
    near = np.abs(at[pick] - times) < 0.04
    return xy[pick], conf[pick] * near[:, None]


def conf_ok(conf):
    return (conf > 0.3).mean() > 0.3


def fit_camera(points3, pixels, weights):
    """Static scaled-orthographic camera: the closest 2x3 similarity to the weighted affine solution."""
    w = weights.ravel()
    x, y = points3.reshape(-1, 3), pixels.reshape(-1, 2)
    x0, y0 = (w @ x) / w.sum(), (w @ y) / w.sum()
    a, b = (x - x0) * np.sqrt(w)[:, None], (y - y0) * np.sqrt(w)[:, None]
    affine = np.linalg.lstsq(a, b, rcond=None)[0].T
    u, _, vt = np.linalg.svd(affine, full_matrices=False)
    for _ in range(50):  # alternate scale and rotation under the orthonormal-rows constraint
        rows = u @ vt
        projected = a @ rows.T
        scale = (b * projected).sum() / (projected ** 2).sum()
        target = b + scale * (a @ rows.T) - scale * (a @ rows.T @ rows @ rows.T)
        u, _, vt = np.linalg.svd(target.T @ a, full_matrices=False)
    return (x - x0) @ (scale * (u @ vt)).T + y0


def angle(a, b):
    cos = (a * b).sum(-1) / np.maximum(np.linalg.norm(a, axis=-1) * np.linalg.norm(b, axis=-1), 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def agreement(points, names, pixels, conf):
    index = {j: i for i, j in enumerate(JOINTS)}
    body = points[:, [names.index(j) for j in JOINTS]]
    w = np.where(conf > 0.3, conf, 0.0)
    # Source may label sides opposite to the export; keep whichever labelling fits better.
    swap = [index[j.replace("left", "tmp").replace("right", "left").replace("tmp", "right")] for j in JOINTS]
    results = []
    for order in (list(range(len(JOINTS))), swap):
        pix, weight = pixels[:, order], w[:, order]
        projected = fit_camera(body, pix, weight).reshape(pix.shape)
        torso = np.median(np.linalg.norm(
            pix[:, [index["left_shoulder"], index["right_shoulder"]]].mean(1)
            - pix[:, [index["left_hip"], index["right_hip"]]].mean(1), axis=-1))
        error = np.linalg.norm(projected - pix, axis=-1)
        rmse = np.sqrt((weight * error ** 2).sum() / weight.sum()) / torso
        bends, trust = {}, {}
        for a, b, c in LIMBS:
            i, j, k = index[a], index[b], index[c]
            source = angle(pix[:, j] - pix[:, i], pix[:, k] - pix[:, j])
            export = angle(projected[:, j] - projected[:, i], projected[:, k] - projected[:, j])
            seen = weight[:, [i, j, k]].min(axis=1) > 0.5
            part = "arm" if b.endswith("elbow") else "leg"
            bends.setdefault(part, []).extend(np.abs(source - export)[seen])
        results.append((rmse, {k: (float(np.median(v)), float(np.percentile(v, 90))) if v else None
                               for k, v in bends.items()}))
    rmse, bends = min(results, key=lambda r: r[0])
    return {"reprojection_rmse_torso": round(float(rmse), 3),
            **{f"{k}_bend_err_deg_med_p90": v and [round(x, 1) for x in v] for k, v in bends.items()}}


def motion(points, names):
    step = np.linalg.norm(np.diff(points, axis=0), axis=-1) * 1000
    seam = np.linalg.norm(points[0] - points[-1], axis=-1) * 1000
    wrists = [names.index("left_wrist"), names.index("right_wrist")]
    ankles = [names.index("left_ankle"), names.index("right_ankle")]
    second = np.linalg.norm(np.diff(points, 2, axis=0), axis=-1) * 1000
    bones = [np.linalg.norm(points[:, names.index(a)] - points[:, names.index(b)], axis=-1)
             for limb in LIMBS for a, b in zip(limb, limb[1:])]
    travel = points[:, ankles][..., [0, 2]]
    return {"wrist_seam_mm": [round(float(v), 1) for v in seam[wrists]],
            "wrist_max_step_mm": [round(float(v), 1) for v in step[:, wrists].max(0)],
            "jitter_2nd_diff_rms_mm": round(float(np.sqrt((second ** 2).mean())), 2),
            "bone_length_std_max_mm": round(float(max(b.std() for b in bones) * 1000), 2),
            "ankle_horizontal_range_mm": [round(float(v), 1) for v in np.ptp(travel, axis=0).max(-1) * 1000],
            "wrist_range_mm": [round(float(v), 1) for v in np.linalg.norm(np.ptp(points[:, wrists], axis=0), axis=-1) * 1000]}


def main(root):
    for name, (run, candidates, legacy_glob) in CASES.items():
        clips = load(REPO / candidates)
        clip = next(c for c in clips if SLUGS[name] in c["exercise_key"]) if run == "pair" else clips[0]
        registration = load(REPO / clip["registration_path"])
        legacy_dir = next(WORK.glob(legacy_glob))
        v2 = next(p for p in (root / run / "output-cold").glob(f"{SLUGS[name]}*/wear/skeleton.preview.json"))
        manifest = load(root / run / "output-cold/v2_manifest.json")
        for label, path in (("legacy", legacy_output(legacy_dir)), ("v2", v2)):
            points, names, times = skeleton(path)
            clock = (REPO / clip["selected_clock_path"] if run == "pair"
                     else legacy_dir / "input/selected_segment.source_frame_clock.json")
            # Detector times are segment-local. v2 runs on a cut segment already export local times.
            local = times - load(clock)["frames"][0]["sourceTimeSec"] if label == "legacy" or run == "pair" else times
            assert conf_ok(observed(registration, local)[1]), f"{name} {label}: clocks do not overlap"
            pixels, conf = observed(registration, local)
            row = {"exercise": name, "engine": label, "frames": len(points),
                   "source_span_s": [round(float(local[0]), 2), round(float(local[-1]), 2)],
                   **agreement(points, names, pixels, conf), **motion(points, names)}
            row["file"] = path.name
            print(json.dumps(row))
        for c in manifest["candidates"]:
            if SLUGS[name] in c["exerciseKey"]:
                print(json.dumps({"exercise": name, "v2_candidate": c["exerciseKey"], "accepted": c["accepted"],
                                  "pad_gaps": [g for g in c["knownGaps"] if g.startswith("pads")]}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
