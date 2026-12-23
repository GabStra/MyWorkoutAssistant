#!/usr/bin/env python3
"""Build a labelled window dataset from exported sensor-session zips.

Usage:
    python3 scripts/build_motion_dataset.py EXPORT_DIR OUT_DIR [--meta list_meta.json] [--hz 25]

EXPORT_DIR holds the zips from Advanced -> Sensor sessions (one per session).
--meta is an optional JSON {"YYYY-MM-DD HH:MM:SS": {"profile": "Profilo: X", "device": "...",
"kind": "..."}} keyed by the session start shown on the phone; it supplies the athlete and
device, which the zips do not carry.

Writes:
    OUT_DIR/windows.csv  one row per labelled window (what, who, when, reps)
    OUT_DIR/windows.npz  per window and sensor an (n, axes) array on a fixed grid,
                         keys "w<id>/<SENSOR>" plus "w<id>/t0" (epoch ms of sample 0)

Window kinds: `set` (entered_set -> set_completed, reps = confirmed actualReps),
`timer` (timed holds), `rest` (rest_started -> next entered_set). Freeform sessions carry no
set labels and are listed in sessions.csv only. Only numpy is required.

Labels are what the athlete confirmed on the watch, not independent ground truth. Split by
session and by athlete when training: windows from one session are strongly correlated.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import io
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from motion_annotation_pkg.loader import _load_chunk  # noqa: E402

SENSORS = {
    "LINEAR_ACCELERATION": 3, "ACCELEROMETER": 3, "GRAVITY": 3, "GYROSCOPE": 3,
    "ROTATION_VECTOR": 4, "HEART_RATE": 1, "PRESSURE": 1,
}
AXES = {1: ("x",), 3: ("x", "y", "z"), 4: ("x", "y", "z", "w")}

# Same movement logged under different workout-plan names. Anything not listed keeps its
# lower-cased original name, so a new name is never silently merged into another class.
CANONICAL = {
    "dual db lateral raises": "dumbbell lateral raise",
    "dumbbell lateral raise": "dumbbell lateral raise",
    "dual db rear delt fly": "dumbbell rear delt fly",
    "dumbbell rear delt fly": "dumbbell rear delt fly",
    "dual db hammer curl": "dumbbell hammer curl",
    "dumbbell hammer curl": "dumbbell hammer curl",
    "incline dual db bench press": "incline dumbbell bench press",
    "incline dumbbell bench press": "incline dumbbell bench press",
    "dual db bench press": "dumbbell bench press",
    "dead bug with db": "dumbbell dead bug",
    "single dumbbell dead bug": "dumbbell dead bug",
    "romanian deadlift": "romanian deadlift",
    "barbell romanian deadlift": "romanian deadlift",
    "pallof press con elastico": "pallof press",
    "cable pallof press": "pallof press",
    "dual db gorilla row": "dumbbell gorilla row",
    "dual db biceps curl": "dumbbell biceps curl",
    "one db overhead triceps extension": "dumbbell overhead triceps extension",
}


def canonical(name: str) -> str:
    key = name.strip().lower()
    return CANONICAL.get(key, key)


def load_session(directory: Path) -> dict[str, np.ndarray]:
    parts = [_load_chunk(Path(f)) for f in sorted(glob.glob(str(directory / "chunk_*.bin.gz")))]
    if not parts:
        return {}
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def channels(a, hz):
    """sensor -> (times_ms, values) sorted, one block per sensor."""
    out = {}
    for name, width in SENSORS.items():
        m = a["sensorType"] == name
        if not m.any():
            continue
        cols = [a["epochTimeMs"][m]] + [a[k][m] for k in AXES[width]]
        blk = np.column_stack(cols)
        blk = blk[np.isfinite(blk).all(axis=1)]
        if name == "HEART_RATE":
            blk = blk[blk[:, 1] > 0]
        if len(blk) < 2:
            continue
        blk = blk[np.argsort(blk[:, 0])]
        out[name] = (blk[:, 0], blk[:, 1:])
    return out


def cut(ch, start, end, hz):
    """Resample every sensor with enough coverage onto [start, end) at `hz`."""
    grid = np.arange(start, end, 1000.0 / hz)
    res = {}
    for name, (t, v) in ch.items():
        lo, hi = np.searchsorted(t, [start, end])
        # require samples across most of the window, otherwise interpolation invents motion
        if hi - lo < 2 or t[max(lo - 1, 0)] > start + 2000 or t[min(hi, len(t) - 1)] < end - 2000:
            continue
        res[name] = np.column_stack([np.interp(grid, t, v[:, i]) for i in range(v.shape[1])]).astype(np.float32)
    return grid[0], res


def session_windows(events):
    """Yield (kind, exercise, setId, setIndex, start, end, reps) for labelled windows."""
    entered, last_rest = {}, None
    rows = sorted(events, key=lambda e: int(e["epochTimeMs"]))
    for e in rows:
        ts = int(e["epochTimeMs"])
        kind = e["eventType"]
        if kind == "entered_set":
            if last_rest is not None:
                yield ("rest", last_rest[1], "", "", last_rest[0], ts, None)
                last_rest = None
            entered[e["setId"]] = (ts, e)
        elif kind == "rest_started":
            last_rest = (ts, e["exerciseName"])
        elif kind == "set_completed" and e["setId"] in entered:
            st, ent = entered.pop(e["setId"])
            reps = int(e["actualReps"]) if e["actualReps"].isdigit() else None
            yield ("set" if reps is not None else "timer", e["exerciseName"], e["setId"],
                   e["setIndex"], st, ts, reps)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export_dir", type=Path)
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--meta", type=Path)
    ap.add_argument("--hz", type=float, default=25.0)
    ap.add_argument("--min-s", type=float, default=3.0)
    ap.add_argument("--max-s", type=float, default=600.0)
    args = ap.parse_args()

    meta = json.loads(args.meta.read_text()) if args.meta else {}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    arrays, manifest, sessions = {}, [], []
    for zpath in sorted(args.export_dir.glob("*.zip")):
        zf = zipfile.ZipFile(zpath)
        sid = zpath.stem
        with tempfile.TemporaryDirectory() as tmp:
            zf.extractall(tmp)
            a = load_session(Path(tmp))
            events = list(csv.DictReader(io.TextIOWrapper(zf.open("events.csv"), "utf-8-sig"))) \
                if "events.csv" in zf.namelist() else []
            if not a:
                continue
            start_ms = int(a["epochTimeMs"].min())
            title = dt.datetime.fromtimestamp(start_ms / 1000).strftime("%Y-%m-%d %H:%M:%S")
            # the phone lists the session start, which can lag the first sample by a few seconds
            # nearest listed start: two watches often start seconds apart on the same day
            gap = {k: abs((dt.datetime.fromisoformat(k) - dt.datetime.fromisoformat(title)).total_seconds())
                   for k in meta}
            nearest = min(gap, key=gap.get) if gap else None
            m = meta[nearest] if nearest is not None and gap[nearest] <= 30 else {}
            athlete = re.sub(r"^Profilo:\s*", "", m.get("profile") or "") or "unknown"
            device = m.get("device", "unknown")
            labelled = [w for w in session_windows(events)] if events else []
            sessions.append(dict(session=sid, start=title, athlete=athlete, device=device,
                                 kind=m.get("kind", ""), events=len(events), windows=len(labelled)))
            if not labelled:
                continue
            ch = channels(a, args.hz)
            for kind, name, set_id, set_index, st, en, reps in labelled:
                dur = (en - st) / 1000
                if name.strip().lower() == "warm-up" or not args.min_s <= dur <= args.max_s:
                    continue
                t0, cutres = cut(ch, st, en, args.hz)
                if not {"LINEAR_ACCELERATION", "GYROSCOPE"} & set(cutres):
                    continue
                wid = len(manifest)
                for sensor, arr in cutres.items():
                    arrays[f"w{wid}/{sensor}"] = arr
                arrays[f"w{wid}/t0"] = np.array([t0])
                manifest.append(dict(
                    id=wid, session=sid, athlete=athlete, device=device, kind=kind,
                    exercise_raw=name, exercise=canonical(name) if kind != "rest" else "rest",
                    set_id=set_id, set_index=set_index, start_ms=st, end_ms=en,
                    duration_s=round(dur, 1), reps=reps if reps is not None else "",
                    sensors="|".join(sorted(cutres)), hz=args.hz))

    for fname, rows in (("windows.csv", manifest), ("sessions.csv", sessions)):
        if rows:
            with (args.out_dir / fname).open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=rows[0].keys())
                w.writeheader()
                w.writerows(rows)
    np.savez_compressed(args.out_dir / "windows.npz", **arrays)
    print(f"{len(sessions)} sessions, {len(manifest)} windows -> {args.out_dir}")
    kinds = {}
    for r in manifest:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    print("by kind:", kinds)


if __name__ == "__main__":
    main()
