"""Report path features of a generated movement that its source video does not have. Report only, never a gate.

The generated joints are seen through a camera fitted to the source, and the paths of whatever moves are compared
with the detector's 2D paths there (reversals, hooks, loops, sideways spread, stopping short) and, along body axes the
camera saw, with the reconstruction's reversals. No
ideal shape and no exercise rule. Joints the detector did not see are not judged; the camera's depth axis is not
evidence, so there only a departure from a plain out-and-back is noted. Lengths are in source torso lengths.

    python -m exercise_motion_v2.path_check <exercise out dir> [--motion skeleton.preview.json]
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from .track2d import clean, torso_segment

MOVER = 0.3          # a point is a main mover when its path spans this much, in the source or the result
TURN = 0.05          # travel back that counts as a reversal; half of it already counts for the source
SPREAD = 0.2         # extra width across the source path's main direction
SHORT = 0.75         # share of the source's travel below which the result stops short
CONFIDENT = 0.5      # median detector confidence below which a joint was not seen
TOGETHER = 0.15      # hands whose separation changes less than this hold one thing
BAD_CAMERA = 0.15    # median reprojection error above which the camera explains too little to compare
SMOOTH_S = 0.1
SHORT_3D = 0.85      # and of the reconstruction's 3D extent, when there is one
DEPTH = 0.8          # an axis this aligned with the camera view is depth: the source cannot judge it

POINTS = {"left_hand": ("left_wrist",), "right_hand": ("right_wrist",), "hands": ("left_wrist", "right_wrist"),
          "left_foot": ("left_ankle",), "right_foot": ("right_ankle",), "hips": ("left_hip", "right_hip")}


def turns(x: np.ndarray, tolerance: float = TURN) -> int:
    """Reversals of a looping coordinate, ignoring travel back below ``tolerance``: a plain out-and-back has 2."""
    x = np.roll(x, -int(np.argmin(x)))
    extreme, rising, count = x[0], True, 0
    for value in np.r_[x[1:], x[0]]:
        if (value - extreme) * (1 if rising else -1) >= 0:
            extreme = value
        elif abs(value - extreme) > tolerance:
            extreme, rising, count = value, not rising, count + 1
    return count + (not rising)


def fit_camera(joints: np.ndarray, image: np.ndarray, weight: np.ndarray):
    """(rotation, scale, shift) of the weak-perspective camera that best shows 3D ``joints`` (N,3) at ``image`` (N,2)."""
    def error(p):
        seen = Rotation.from_rotvec(p[:3]).apply(joints)[:, :2] * np.exp(p[3]) + p[4:]
        return ((seen - image) * weight[:, None]).ravel()

    scale = np.log(np.std(image, axis=0).sum() / max(np.std(joints, axis=0).sum(), 1e-9))
    fits = []
    for yaw in range(0, 360, 45):
        # image y grows downward: start from a camera turned half way round its view axis
        start = (Rotation.from_euler("x", 180, degrees=True) * Rotation.from_euler("y", yaw, degrees=True))
        fits.append(least_squares(error, np.r_[start.as_rotvec(), scale, image.mean(0)], loss="soft_l1", f_scale=.1,
                                  max_nfev=200))
    p = min(fits, key=lambda f: f.cost).x
    return Rotation.from_rotvec(p[:3]).as_matrix(), float(np.exp(p[3])), p[4:]


def compare(source: np.ndarray, result: np.ndarray) -> tuple[list[str], dict]:
    """Features of the ``result`` path (T,2) that the ``source`` path (S,2) does not have, both looping."""
    centred = source - source.mean(0)
    axes = np.linalg.svd(centred, full_matrices=False)[2]  # main direction, then across it
    a, b = centred @ axes.T, (result - result.mean(0)) @ axes.T
    counts = {name: (turns(a[:, k], TURN / 2), turns(b[:, k])) for k, name in enumerate(("along", "across"))}
    span = {name: (float(np.ptp(a[:, k])), float(np.ptp(b[:, k]))) for k, name in enumerate(("along", "across"))}
    found = [f"extra_reversals_{name}:{got}_vs_{had}" for name, (had, got) in counts.items() if got > had]
    if span["across"][1] > span["across"][0] + SPREAD:
        found.append("wider_than_source:{1:.2f}_vs_{0:.2f}".format(*span["across"]))
    if span["along"][1] < SHORT * span["along"][0] and span["along"][0] - span["along"][1] > TURN:
        found.append("stops_short:{1:.2f}_vs_{0:.2f}".format(*span["along"]))
    return found, {"turns": counts, "span": span}


def body_axes(joints: dict[str, np.ndarray]) -> np.ndarray:
    """Rows: vertical, sagittal (front-back, head-foot when lying), lateral, from the body's own left-right line."""
    across = [joints[f"left_{n}"] - joints[f"right_{n}"] for n in ("hip", "shoulder", "foot", "ankle")
              if f"left_{n}" in joints and f"right_{n}" in joints]
    lateral = np.median(np.sum(across, axis=0), axis=0) * (1, 0, 1) if across else np.zeros(3)
    if np.linalg.norm(lateral) < .05:  # lying on a side: no level left-right line
        lateral = np.array([1., 0., 0.])
    lateral /= np.linalg.norm(lateral)
    up = np.array([0., 1., 0.])
    return np.stack([up, np.cross(up, lateral), lateral])


def report(generated: dict[str, np.ndarray], frame_index: np.ndarray, times_s: np.ndarray, frames: list[dict],
           aspect: float, *, held: dict[str, np.ndarray] | None = None, recon: dict[str, np.ndarray] | None = None,
           recon_times_s: np.ndarray | None = None) -> dict:
    """``generated``: joint -> (T,3), +y up, showing parent video frames ``frame_index`` at playback ``times_s``.

    ``frames``: the detector's. ``held``: implement -> (T,3) centre. ``recon``: the reconstructed joints.
    """
    frames = clean(frames, aspect)
    at = np.array([f.get("sourceParentFrameIndex", f.get("sourceFrameIndex")) for f in frames], float)
    used = (at >= frame_index.min()) & (at <= frame_index.max())  # the stretch of video the motion shows
    frames, at = [f for f, keep in zip(frames, used) if keep], at[used]
    torso = float(np.median([t[1] for f in frames if (t := torso_segment(f["joints"], aspect))]))
    names = [n for n in sorted({n for f in frames for n in f["joints"]}) if n in generated]
    tracks, seen = {}, {}
    for name in names:
        have = np.array([name in f["joints"] for f in frames])
        confidence = [f.get("jointConfidence", {}).get(name, 1.) for f in frames]
        seen[name] = float(np.median(confidence)) >= CONFIDENT and have.mean() >= .8
        if not have.any():
            continue
        points = np.array([f["joints"][name][:2] for f in frames if name in f["joints"]], float) * (aspect, 1.)
        tracks[name] = np.column_stack([np.interp(at, at[have], points[:, k]) for k in range(2)]) / torso

    visible = [n for n in names if seen[n]]
    if not visible:
        raise ValueError("no joint was seen well enough to place a camera")
    order = np.argsort(frame_index, kind="stable")
    paired = lambda name: np.column_stack([np.interp(frame_index, at, tracks[name][:, k]) for k in range(2)])  # noqa: E731
    xyz = np.concatenate([generated[n][order] for n in visible])
    image = np.concatenate([paired(n)[order] for n in visible])
    rotation, scale, shift = fit_camera(xyz, image, np.ones(len(xyz)))
    error = np.median(np.linalg.norm(xyz @ rotation[:2].T * scale + shift - image, axis=1))

    def smooth(x, t):
        steps = np.diff(t)
        return gaussian_filter1d(x, SMOOTH_S / float(np.median(steps[steps > 0])), axis=0, mode="wrap")

    def point(joints, parts):
        return sum(joints[p] for p in parts) / len(parts) if all(p in joints for p in parts) else None

    points = dict(POINTS, head=("head",))
    wrists = [generated.get(f"{side}_wrist") for side in ("left", "right")]
    together = all(w is not None for w in wrists) and all(seen.get(f"{s}_wrist") for s in ("left", "right")) \
        and np.ptp(np.linalg.norm(wrists[0] - wrists[1], axis=1)) * scale < TOGETHER
    for name in ("left_hand", "right_hand") if together else ("hands",):
        del points[name]
    paths = {label: (path, parts) for label, parts in points.items() if (path := point(generated, parts)) is not None}
    for label, path in (held or {}).items():  # what is held is where the hands are
        nearest = min(("left_wrist",), ("right_wrist",),
                      key=lambda p: np.linalg.norm(np.median(point(generated, p) - path, axis=0)))
        paths[label] = (path, ("left_wrist", "right_wrist") if label == "barbell" else nearest)

    result = {"cameraError": round(float(error), 3), "comparable": bool(error <= BAD_CAMERA), "points": {}}
    for label, (path, parts) in paths.items():
        path = smooth(path, times_s) * scale
        flat = path @ rotation.T  # image x, image y, depth
        source = smooth(sum(tracks[p] for p in parts) / len(parts), at / max(np.ptp(at), 1) * np.ptp(times_s)) \
            if all(seen.get(p) for p in parts) else None
        extent = max(float(np.linalg.norm(np.ptp(x, axis=0))) for x in (flat[:, :2], source) if x is not None)
        if extent < MOVER:
            continue
        entry = {"extent": round(extent, 2), "flags": [], "notes": []}
        result["points"][label] = entry
        if source is None:
            entry["notes"].append("not_seen_in_source")
            continue
        if not result["comparable"]:
            entry["notes"].append("camera_does_not_explain_source")
            continue
        entry["flags"], entry["measured"] = compare(source, flat[:, :2])
        reference = point(recon, parts) if recon else None
        if reference is None:
            continue
        reference = smooth(reference, recon_times_s) * scale
        # a camera scale error must not read as a short movement: the reconstruction has to agree
        if np.linalg.norm(np.ptp(path, axis=0)) >= SHORT_3D * np.linalg.norm(np.ptp(reference, axis=0)):
            entry["flags"] = [f for f in entry["flags"] if not f.startswith("stops_short")]
        for axis, mine, theirs in zip(("vertical", "sagittal", "lateral"), body_axes(generated), body_axes(recon)):
            got, had = turns(path @ mine), turns(reference @ theirs, TURN / 2)
            if got <= had:
                continue
            if abs(rotation[2] @ mine) < DEPTH:
                entry["flags"].append(f"extra_reversals_{axis}_vs_reconstruction:{got}_vs_{had}")
            else:  # mostly the camera's depth: the source cannot say, only that this is not a plain out-and-back
                entry["notes"].append(f"{axis}_reverses_{got}_times_unverifiable")
    result["flagged"] = sorted(k for k, v in result["points"].items() if v["flags"])
    return result


def _aspect(registration: Path, document: dict) -> float:
    evidence = document.get("imageEvidence")
    if evidence:
        return evidence["imageWidth"] / evidence["imageHeight"]
    video = next(registration.parent.glob("*.mp4"))
    size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                           "-of", "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout
    width, height = map(int, size.strip().split(",")[:2])
    return width / height


def _joints(motion: dict) -> dict[str, np.ndarray]:
    return {n: np.array([f["joints"][n] for f in motion["frames"]], float) for n in motion["frames"][0]["joints"]}


def _held(motion: dict) -> dict[str, np.ndarray]:
    """Per-frame centres of the implements the viewer draws."""
    objects = motion.get("equipmentConstraints", {}).get("scene", {}).get("objects", [])
    moving = [o for o in objects if len(o.get("poses", [])) == len(motion["frames"])]
    return {o["kind"].lower() + (f"_{i}" if len(moving) > 1 else ""):
            np.array([p["translation"] for p in o["poses"]], float) for i, o in enumerate(moving)}


def check_output(directory: Path, motion: Path | None = None) -> dict:
    """The report for one generated exercise directory (``clips.json`` and ``output/``).

    ``motion``: another ``wear/skeleton.preview.json`` of the same source clip.
    """
    clips = json.loads((directory / "clips.json").read_text())
    key = clips[0]["exercise_key"]
    made_dir = directory / "output" / key
    made = json.loads((motion or made_dir / "wear" / "skeleton.preview.json").read_text())
    manifest = json.loads((directory / "output" / "v2_manifest.json").read_text())
    wanted = manifest["winner"].get("meta", {}).get("sourceVideoSha256", "?")[:12]
    matching = [c for c in clips if wanted in c["registration_path"]]
    if not matching and len(clips) > 1:
        raise ValueError("cannot tell which source clip the motion came from")
    registration = Path((matching or clips)[0]["registration_path"])
    document = json.loads(registration.read_text())
    cleaned = made_dir / "cleaned" / "motion.cleaned.json"
    recon = json.loads(cleaned.read_text()) if cleaned.is_file() else None
    return report(
        _joints(made), np.array([f["sourceFrameIndex"] for f in made["frames"]], float),
        np.array([f["timeSec"] for f in made["frames"]], float), document["pose"]["frames"],
        _aspect(registration, document), held=_held(made), recon=recon and _joints(recon),
        recon_times_s=recon and np.array([f["timeSec"] for f in recon["frames"]], float))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("directory", type=Path, nargs="+")
    parser.add_argument("--motion", type=Path)
    args = parser.parse_args()
    for directory in args.directory:
        try:
            print(json.dumps({"exercise": directory.name, **check_output(directory, args.motion)}))
        except (OSError, ValueError, KeyError, StopIteration) as error:
            print(json.dumps({"exercise": directory.name, "error": f"{type(error).__name__}: {error}"}))
