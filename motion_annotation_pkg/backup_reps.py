"""Read-only, offline rep estimates from multi-profile motion backups."""
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import io
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

import numpy as np
from scipy.signal import find_peaks

from .loader import _decode_binary_chunk, _decode_csv_chunk
from .exercise_fusion import (
    ExerciseFusion, StrokeRun, exercise_key, interpret_cycles, per_side_ids, workout_priors,
)
from .signals import lowpass_filter

# Approximate signal scales, downweighting correlated orientation channels.
CHANNELS = {
    "GYROSCOPE": ("xyz", 0.5),
    "LINEAR_ACCELERATION": ("xyz", 1.5),
    "ACCELEROMETER": ("xyz", 4.0),
    "GRAVITY": ("xyz", 4.0),
    "ROTATION_VECTOR": ("xyzw", 0.2),
    "PRESSURE": ("x", 0.08),
    "HEART_RATE": ("x", None),
}


def unpack(item):
    return gzip.decompress(base64.b64decode(item["gzipBase64"]))


def motion_samples(chunks):
    parts = defaultdict(list)
    for item in chunks:
        data = unpack(item)
        if data.startswith(b"\x1f\x8b"):
            data = gzip.decompress(data)
        if data.startswith(b"MCF"):
            chunk = _decode_binary_chunk(data)
        else:
            chunk = _decode_csv_chunk(io.StringIO(data.decode("utf-8-sig")))
        for sensor, (axes, _) in CHANNELS.items():
            mask = chunk["sensorType"] == sensor
            if mask.any():
                parts[sensor].append(np.column_stack([
                    chunk[key][mask] for key in ("epochTimeMs", *axes)
                ]))
    result = {}
    for sensor, blocks in parts.items():
        samples = np.concatenate(blocks)
        result[sensor] = samples[np.argsort(samples[:, 0])]
    return result


def aligned_channels(samples, grid, end):
    """Keep heart rate at its native cadence; it is context, not a stroke."""
    for sensor, data in samples.items():
        left, right = np.searchsorted(data[:, 0], [grid[0], end])
        block = data[left:right]
        block = block[np.isfinite(block).all(axis=1)]
        if sensor == "HEART_RATE":
            valid = block[block[:, 1] > 0]
            if len(valid) >= 5:
                yield sensor, valid
            continue
        if len(block) < len(grid) // 2 or np.diff(block[:, 0], prepend=grid[0], append=end).max() > 1000:
            continue
        values = block[:, 1:]
        if sensor == "ROTATION_VECTOR":
            norms = np.linalg.norm(values, axis=1)
            if np.any(norms < 1e-6):
                continue
            values = values / norms[:, None]
            # q and -q represent the same orientation. Unwrap before interpolation.
            flips = np.sum(values[1:] * values[:-1], axis=1) < 0
            values[1:] *= np.cumprod(np.where(flips, -1, 1))[:, None]
        yield sensor, np.array([
            lowpass_filter(np.interp(grid, block[:, 0], axis), 10, 2) / CHANNELS[sensor][1]
            for axis in values.T
        ])


def effort_weight(heart, start, end):
    """Small tie-break for similar runs; missing pulse data is neutral."""
    if heart is None:
        return 1.0
    left, right = np.searchsorted(heart[:, 0], [start, end])
    pulse = heart[left:right, 1]
    if len(pulse) < 8:
        return 1.0
    rise = np.median(pulse[-4:]) - np.median(pulse[:4])
    return 1.0 + 0.05 * np.clip(rise / 15, 0, 1)


def detect_run(channels, start, end):
    """Match repeated multiaxis strokes without a prescribed count or exercise label."""
    if end - start < 8000:
        return None, "short window"
    grid = np.arange(start, end, 100)
    if not channels.keys() - {"HEART_RATE", "PRESSURE"}:
        return None, "incomplete capture"
    signals = np.vstack([v for k, v in channels.items() if k != "HEART_RATE"])
    # Center each two-second template separately to remove orientation drift.
    windows = np.lib.stride_tricks.sliding_window_view(signals, 20, axis=1)
    centered = windows - windows.mean(axis=2, keepdims=True)
    vectors = centered.transpose(1, 0, 2).reshape(len(grid) - 19, -1)
    energy = np.sum(vectors ** 2, axis=1)
    best_score, best_run = 0, None
    # Similarity penalizes amplitude differences as well as waveform differences.
    for i in range(0, len(vectors), 4):
        if energy[i] < 4:
            continue
        similarity = 2 * np.einsum("ij,j->i", vectors, vectors[i]) / (energy + energy[i])
        peaks = find_peaks(similarity, height=0.58, distance=13)[0]
        for run in np.split(peaks, np.flatnonzero(np.diff(peaks) > 68) + 1):
            if len(run) < 4:
                continue
            periods = np.diff(run)
            variation = periods.std() / periods.mean()
            if variation > 0.25:
                continue
            score = similarity[run].sum() * (1 - variation)
            if score * 1.05 <= best_score:
                continue
            score *= effort_weight(channels.get("HEART_RATE"), grid[run[0]], grid[run[-1] + 19])
            if score > best_score:
                best_score, best_run = score, StrokeRun(tuple(run + 10))
    return (best_run, "estimated") if best_run else (None, "no stable sequence")


def estimate(channels, start, end):
    run, status = detect_run(channels, start, end)
    return run.count if run else None, status


def sensor_views(channels, start, end):
    base, status = detect_run(channels, start, end)
    if not base:
        return {}, status
    runs = {"combined": base}
    for name, sensors in (
        ("rotation", {"GYROSCOPE"}),
        ("translation", {"LINEAR_ACCELERATION"}),
        ("orientation", {"GRAVITY", "ROTATION_VECTOR"}),
        ("acceleration", {"ACCELEROMETER"}),
    ):
        subset = {k: v for k, v in channels.items() if k in sensors or k == "HEART_RATE"}
        run, _ = detect_run(subset, start, end)
        if run:
            runs[name] = run
    return runs, status


def previous_counts(rows):
    """Compare with the same set position in an earlier workout, never this one."""
    previous = {}
    latest = {}
    for row in sorted(rows, key=lambda row: row.get("startTime") or ""):
        definition = row.get("exerciseDefinitionIdSnapshot") or row.get("recurringExerciseId")
        if not definition or row.get("skipped") or not row.get("startTime"):
            continue
        key = (definition, row.get("order"), row["setData"].get("subCategory"))
        prior = latest.get(key)
        if prior and prior["workoutHistoryId"] != row["workoutHistoryId"] and prior["endTime"] < row["startTime"]:
            previous[row["id"]] = prior["setData"]["actualReps"]
        if row.get("endTime") and (row["setData"].get("actualReps") or 0) > 0:
            latest[key] = row
    return previous


def review_reason(count, prior):
    if count is None or prior is None or abs(count - prior) <= 2:
        return ""
    if abs(2 * count - prior) <= 2:
        return "possible half count"
    if abs(count - 2 * prior) <= 2:
        return "possible double count"
    return "differs from prior workout"


def match_sessions(backup, zone):
    history = defaultdict(list)
    for profile in backup["profiles"]:
        previous = previous_counts(profile["backup"]["SetHistories"])
        fallback = workout_priors(profile["backup"])
        for row in profile["backup"]["SetHistories"]:
            if row.get("skipped") or not row.get("endTime") or not row.get("startTime"):
                continue
            if row["setData"]["type"] not in ("WeightSetData", "BodyWeightSetData"):
                continue
            start, end = [
                round(datetime.fromisoformat(row[key]).replace(tzinfo=zone).timestamp() * 1000)
                for key in ("startTime", "endTime")
            ]
            history[row["setId"]].append((profile, row, start, end, previous.get(row["id"]),
                                          fallback.get(row["id"])))

    sessions = defaultdict(dict)
    for item in backup["motionCaptureFiles"]:
        path = PurePosixPath(item["relativePath"])
        sessions[path.parent.name][path.name] = item
    for session, files in sessions.items():
        if "events.csv" not in files:
            continue
        events = csv.DictReader(io.StringIO(unpack(files["events.csv"]).decode("utf-8-sig")))
        matches = defaultdict(list)
        for event in events:
            if event["eventType"] != "set_completed":
                continue
            candidates = [h for h in history[event["setId"]]
                          if h[1]["exerciseId"] == event["exerciseId"]
                          and abs(h[3] - int(event["epochTimeMs"])) <= 15000]
            if len(candidates) == 1:
                matches[candidates[0][1]["id"]].append((*candidates[0], event))
        if matches:
            chunks = [item for name, item in files.items() if name.startswith("chunk_")]
            yield session, matches, chunks


def suggestion(count, prior):
    """Conservative review default, not a second measurement of motion."""
    if count is None or prior is None:
        return count
    if abs(count - prior) > 2:
        return prior
    return prior + max(-1, min(1, count - prior))


def analyze(backup, zone):
    fusion = ExerciseFusion()
    per_side = set(per_side_ids(backup["sharedStore"]["workouts"]))
    sessions = sorted(match_sessions(backup, zone), key=lambda s: min(g[0][2] for g in s[1].values()))
    for session, matches, chunks in sessions:
        samples = motion_samples(chunks)
        for group in matches.values():
            profile, row, start, end, previous, fallback, event = group[0]
            prior = previous or fallback
            key = (profile["profileId"], exercise_key(row))
            workout = row["workoutHistoryId"]
            overlap = any(other is not group and other[0][2] < end and start < other[0][3]
                          for other in matches.values())
            channels, runs = {}, {}
            count, cycles, convention, source = None, None, "", ""
            if len(group) != 1 or overlap:
                status = "ambiguous window"
            else:
                if end - start >= 8000:
                    channels = dict(aligned_channels(samples, np.arange(start, end, 100), end))
                runs, status = sensor_views(channels, start, end)
            if runs:
                cycles, source = fusion.predict(key, workout, start, runs, channels, prior)
                count, convention = interpret_cycles(
                    cycles, prior, row["exerciseId"] in per_side, channels, runs["combined"]
                )
            suggested = suggestion(count, prior)
            logged = row["setData"].get("actualReps")
            if runs:
                fusion.observe(key, workout, end, runs, logged, channels)
            yield dict(profile=profile["profileName"], session=session, workout=workout,
                       history=row["id"], start=row["startTime"], exercise=event["exerciseName"],
                       seconds=(end-start)/1000, estimated=count, logged=logged,
                       error=None if count is None or logged is None else count - logged,
                       previous=previous, prior=prior, suggested=suggested,
                       baseline=runs["combined"].count if runs else None,
                       cycles=cycles, source=source, convention=convention,
                       views="|".join(f"{k}:{v.count}" for k, v in runs.items()),
                       review="confirm other side" if convention == "inferred alternating sides"
                       else review_reason(count, prior), status=status,
                       sensors="|".join(channels))


def shadow_rows(backup):
    """Read the recorded watch predictions, never substitute a retrospective estimate."""
    exercises = {e["id"]: e["name"] for e in backup["sharedStore"]["exerciseDefinitions"]}
    profiles = {w["id"]: p["profileName"] for p in backup["profiles"]
                for w in p["backup"]["WorkoutHistories"]}
    for item in backup["motionCaptureFiles"]:
        path = PurePosixPath(item["relativePath"])
        if path.name != "shadow_reps.csv":
            continue
        for row in csv.DictReader(io.StringIO(unpack(item).decode("utf-8-sig"))):
            if row["session"] != path.parent.name or row["version"] != "1":
                raise ValueError(f"Unexpected shadow report identity or version: {path}")
            yield dict(profile=profiles.get(row["workout"], ""), name=exercises.get(row["definition"], ""), **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--shadow-only", action="store_true", help="Extract actual Wear predictions from a full backup")
    parser.add_argument("--timezone", help="IANA zone for local history timestamps (default: system local)")
    args = parser.parse_args()
    if args.output.resolve() == args.backup.resolve():
        parser.error("Choose a separate output file")
    backup = json.loads(args.backup.read_bytes())
    if args.shadow_only:
        rows = list(shadow_rows(backup))
        if not rows:
            parser.error("No watch shadow reports in this backup")
    else:
        rows = list(analyze(backup, ZoneInfo(args.timezone) if args.timezone else None))
    if not rows:
        parser.error("No matching completed rep sets; check the backup and timezone")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    if args.shadow_only:
        errors = [abs(int(r["error"])) for r in rows if r["error"]]
        print(f"Wear predictions: {len(errors)}/{len(rows)} confirmed sets")
        if errors:
            print(f"Exact: {errors.count(0)}, within one: {sum(e <= 1 for e in errors)}, MAE: {np.mean(errors):.2f}")
        return
    print(dict(Counter(r["status"] for r in rows)))
    scored = [r for r in rows if r["error"] is not None]
    for key in ("baseline", "estimated", "suggested"):
        errors = [abs(r[key] - r["logged"]) for r in scored]
        if errors:
            print(f"{key}: exact {errors.count(0)}/{len(errors)}, "
                  f"within one {sum(e <= 1 for e in errors)}/{len(errors)}, MAE {np.mean(errors):.2f}")
    paired = [r for r in rows if r["error"] is not None and r["previous"] is not None]
    if paired:
        for key in ("estimated", "previous", "suggested"):
            mae = np.mean([abs(r[key] - r["logged"]) for r in paired])
            print(f"{key} MAE on {len(paired)} comparable sets: {mae:.2f}")


if __name__ == "__main__":
    main()
