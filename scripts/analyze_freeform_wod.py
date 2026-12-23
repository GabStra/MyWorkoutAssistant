#!/usr/bin/env python3
"""Detect what was done, when, and how many reps in an exported freeform sensor session.

Built for an interval WOD of N rounds of "E on : E off" where each work interval is
  alt. dumbbell snatch -> box jump overs -> max-effort cardio machine.

Usage:
    python3 scripts/analyze_freeform_wod.py SESSION_DIR [--rounds 6] [--period 240] [--on 120]
        [--snatch 12] [--box 15] [--json out.json]

SESSION_DIR is an unzipped export from Advanced -> Sensor sessions (chunk_*.bin.gz).
Only numpy is required. Everything here is heuristic and tuned on one WOD/two athletes;
the prescribed counts are an expectation to compare against, never a number we copy.
Calories cannot be measured from a wrist and are not reported.

Reliability (checked on one session pair, 12 intervals):
  * interval times, the cardio start and the cardio rhythm are stable and usable;
  * snatch cycles come from the project's rep estimator and need scipy (see requirements note
    in motion_annotation_pkg); they were steady for one athlete (6-7 per round) and absent
    for the other, so treat them as experimental;
  * box-jump overs are not measurable from the wrist and are reported as prescribed only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from motion_annotation_pkg.loader import _load_chunk  # noqa: E402

FS = 50.0
SNATCH_WINDOW_S = (6, 28)  # seconds into a work interval; box jumps start ~26 s in


def load_session(session_dir: Path) -> dict[str, np.ndarray]:
    parts = [_load_chunk(Path(f)) for f in sorted(glob.glob(str(session_dir / "chunk_*.bin.gz")))]
    if not parts:
        raise SystemExit(f"No chunk_*.bin.gz files in {session_dir}")
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


def sensor(a, name):
    m = a["sensorType"] == name
    return a["epochTimeMs"][m], np.stack([a["x"][m], a["y"][m], a["z"][m]], 1)


def smooth(x, w):
    return np.convolve(x, np.ones(w) / w, "same")


# ---------------------------------------------------------------- interval grid
def per_second_energy(a):
    t0 = a["epochTimeMs"].min()
    feats = []
    for name in ("LINEAR_ACCELERATION", "GYROSCOPE"):
        t, v = sensor(a, name)
        mag = np.linalg.norm(v, axis=1)
        sec = ((t - t0) // 1000).astype(int)
        n = sec.max() + 1
        sums = np.bincount(sec, mag, n)
        sums2 = np.bincount(sec, mag**2, n)
        cnt = np.maximum(np.bincount(sec, minlength=n), 1)
        std = np.sqrt(np.maximum(sums2 / cnt - (sums / cnt) ** 2, 0))
        feats.append(np.nan_to_num(std))
    z = lambda x: (x - np.median(x)) / (np.percentile(x, 90) - np.median(x) + 1e-9)
    return t0, smooth(z(feats[0]) + z(feats[1]), 5)


def fit_grid(E, rounds, period, on):
    """Offset of `rounds` repeating on/off windows. The period is the WOD clock, so it is
    fixed: letting it float lets the fit drift seconds per round and misplaces later rounds.
    The recording may stop before the last rest ends, so that round's contrast uses the
    rest before it instead."""
    off = period - on
    best = None
    for o in range(0, len(E) - ((rounds - 1) * period + on) + 1):
        c = []
        for k in range(rounds):
            s0 = o + k * period
            after = E[s0 + on + 5:s0 + period - 5]
            rest = after if len(after) >= off - 10 else E[s0 - off + 5:s0 - 5]
            if len(rest) == 0:
                break
            c.append(E[s0 + 5:s0 + on - 5].mean() - rest.mean())
        if len(c) == rounds and (best is None or min(c) > best[0]):
            best = (min(c), period, o, c)
    if best is None:
        raise SystemExit("Recording is too short for the requested rounds")
    return best


# ------------------------------------------------------------------ per interval
def window(a, ms0, dur_ms):
    out = {}
    for name, key in (("LINEAR_ACCELERATION", "lin"), ("GYROSCOPE", "gyr"),
                      ("GRAVITY", "grav"), ("PRESSURE", "p")):
        t, v = sensor(a, name)
        m = (t >= ms0) & (t < ms0 + dur_ms)
        out[key] = (t[m] - ms0, v[m])
    return out


def snatch_estimate(a, ms0):
    """Wrist-stroke count from the project's own estimator (motion_annotation_pkg.backup_reps),
    the same code that scores sets on the watch. Returns (combined, per-view counts, status)."""
    try:
        from motion_annotation_pkg import backup_reps as B
    except ImportError as exc:  # scipy is a hard dependency of that estimator
        raise SystemExit(f"Rep estimation needs scipy: {exc}")
    smp = {}
    for sensor_name, (axes, _) in B.CHANNELS.items():
        m = a["sensorType"] == sensor_name
        if m.any():
            blk = np.column_stack([a[k][m] for k in ("epochTimeMs", *axes)])
            smp[sensor_name] = blk[np.argsort(blk[:, 0])]
    start, end = ms0 + SNATCH_WINDOW_S[0] * 1000, ms0 + SNATCH_WINDOW_S[1] * 1000
    grid = np.arange(start, end, 100)
    views, status = B.sensor_views(dict(B.aligned_channels(smp, grid, end)), start, end)
    counts = {k: v.count for k, v in views.items()}
    return counts.get("combined"), counts, status


def cardio_start(w):
    """First quiet gap (low wrist rotation) after the skill block; falls back to 80 s."""
    tg, g = w["gyr"]
    gm = np.linalg.norm(g, axis=1)
    sec = (tg // 1000).astype(int)
    per = np.array([gm[sec == i].mean() if (sec == i).any() else 0 for i in range(120)])
    ref = np.median(per[10:70])
    for s in range(60, 112):
        if per[s:s + 2].mean() < 0.3 * ref:
            return float(s)
    return 80.0


def cardio_signature(w, start_s):
    t, lin = w["lin"]
    s0 = max(start_s + 5, 85.0)
    tt = np.arange(s0 * 1000, 120000, 20)
    if len(tt) < 500:
        return {}
    x = np.stack([np.interp(tt, t, lin[:, i]) for i in range(3)], 1)
    x = x - x.mean(0)
    _, sv, vt = np.linalg.svd(x, full_matrices=False)
    pc = x @ vt[0]
    spec = np.abs(np.fft.rfft(pc * np.hanning(len(pc)))) ** 2
    fr = np.fft.rfftfreq(len(pc), 1 / FS)
    band = (fr >= 0.3) & (fr <= 3.5)
    i = np.argmax(spec * band)
    f = fr[i]
    harm = spec[np.argmin(abs(fr - 2 * f))] / spec[i]
    return {"freq_hz": round(float(f), 2), "axis_share": round(float(sv[0] ** 2 / (sv ** 2).sum()), 2),
            "harmonic_ratio": round(float(harm), 3), "rms": round(float(np.sqrt((x**2).sum(1).mean())), 1)}


def machine_guess(signatures):
    """Smooth single-axis sinusoid -> crank-like (bike); multi-axis, harmonic-rich -> stroke-like."""
    sig = [s for s in signatures if s]
    if not sig:
        return "unknown"
    axis = np.median([s["axis_share"] for s in sig])
    harm = np.median([s["harmonic_ratio"] for s in sig])
    if axis > 0.7 and harm < 0.1:
        return "bike-like (smooth, one-axis, sinusoidal)"
    if axis < 0.65:
        return "rower-like (multi-axis, harmonic-rich) - low confidence"
    return "unknown"


def analyze(a, rounds, period, on, snatch_rx, box_rx):
    t0, E = per_second_energy(a)
    score, p, o, contrast = fit_grid(E, rounds, period, on)
    result = {"grid_min_contrast": round(float(score), 2), "period_s": p, "intervals": []}
    sigs = []
    for k in range(rounds):
        start_s = o + k * p
        ms0 = int(t0 + start_s * 1000)
        w = window(a, ms0, on * 1000)
        cs = cardio_start(w)
        cycles, views, status = snatch_estimate(a, ms0)
        sig = cardio_signature(w, cs)
        sigs.append(sig)
        wall = dt.datetime.fromtimestamp(ms0 / 1000)
        result["intervals"].append({
            "round": k + 1,
            "start": wall.strftime("%H:%M:%S"),
            # one wrist sees one swing per cycle, so alternating reps are counted per arm
            "snatch": {"prescribed_reps": snatch_rx, "wrist_cycles": cycles, "views": views,
                       "status": status},
            "box_jump_overs": {"prescribed_reps": box_rx, "measured": None,
                               "note": "not measurable from the wrist; assumed as prescribed"},
            "cardio": {"starts_at_s": cs, "duration_s": round(on - cs, 1), **sig},
        })
    result["cardio_machine"] = machine_guess(sigs)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session_dir", type=Path)
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--period", type=int, default=240)
    ap.add_argument("--on", type=int, default=120)
    ap.add_argument("--snatch", type=int, default=12, help="prescribed total snatch reps")
    ap.add_argument("--box", type=int, default=15, help="prescribed box jump overs")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    res = analyze(load_session(args.session_dir), args.rounds, args.period, args.on,
                  args.snatch, args.box)
    print(f"grid min-contrast={res['grid_min_contrast']} period={res['period_s']}s  "
          f"cardio machine: {res['cardio_machine']}")
    print("snatch cycles are EXPERIMENTAL (project estimator, unvalidated on this movement); "
          "box jumps are not measured")
    print(f"round start     snatch wrist cycles (Rx {args.snatch} alt reps = {args.snatch // 2} per arm)"
          "   cardio from  freq")
    for r in res["intervals"]:
        s_, c = r["snatch"], r["cardio"]
        cyc = s_["wrist_cycles"] if s_["wrist_cycles"] is not None else f"- ({s_['status']})"
        print(f"  {r['round']}  {r['start']}   {str(cyc):<34}  {c['starts_at_s']:.0f}s       {c.get('freq_hz', '?')} Hz")
    if args.json:
        args.json.write_text(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
