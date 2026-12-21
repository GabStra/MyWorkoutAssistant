# Exercise motion regression baselines

Use these controls for behavior-preserving changes. They describe the **2026-12-21 snapshot**, not the active run or a release decision. The recorded integrated diff SHA-256 `b5f14b41fe30adfd178464d304f2032ae028634e172b7045f72f6d6463761956` matches `git diff 6091205ea 594d395aa | sha256sum`. The comparison used frozen pre-dispatch sources that already included other edits. Do not equate “before” with the parent commit. Record HEAD, dirty diff and input hashes before and after each comparison. If a producer changed concurrently, discard attribution to the proposed change.

## Read-only pair check

Run from the repository root. This checks retained inputs, [stage loader](../exercise_motion_pkg/stage_cache.py) integrity and recent reuse without fitting, rendering or resuming anything. Local build artifacts and temporary receipts can expire. A missing fixture means **unknown**. Never restore it by starting the worker.

```bash
.venv-linux/bin/python -B - <<'PY'
from hashlib import sha256
import json
from pathlib import Path
from exercise_motion_pkg.stage_cache import load_stage_with_reason

work = Path("build/exercise_motion/jen2-overlap-o87UitBn/work")
pair = [
    ("incline-dumbbell-bench-press", "luxwvgrpwrk", "source-1",
     "a0f4d74a53277beb343a2862a3988ab40bfe064defc8e82bb9fb6be6218dbefc"),
    ("dumbbell-lateral-raise", "c-54btu2cic-window-02-10983-20983", "full-input",
     "ca479d0500da6a82f3d159d5c9e63a8d13f83b7eccafa0d170d06678a5de7785"),
]
for name, source, variant, digest in pair:
    root = work / name / "bake" / f"{name}-001-{source}"
    skeleton = root / "wear" / f"skeleton.baked.{variant}.adaptive-baseline.json"
    assert sha256(skeleton.read_bytes()).hexdigest() == digest, skeleton
    for stage in ("generation", "baked_stage"):
        path = root / f"{stage}_checkpoint.json"
        record = json.loads(path.read_bytes())
        key = record["key"]
        payload, reason = load_stage_with_reason(path, key)
        assert payload is not None, (path, reason)
        assert load_stage_with_reason(path, key + "!")[1] == "key_changed"
        history = root / f"{stage}_key_components.jsonl"
        rows = [json.loads(line) for line in history.read_text().splitlines()]
        print(name, stage, key[:8], len(record["outputs"]),
              sum(row["hit"] for row in rows), len(rows), rows[-1]["outcome"])
PY
```

| Candidate | Generation key / outputs / hits | Bake key / outputs / hits | Last bake miss |
|---|---|---|---|
| Incline dumbbell bench press, LUxWvGRpwrk | 6b8fe179 / 11 / 1 of 6 | 0db33071 / 2 / 0 of 2 | checkpoint_missing |
| Dumbbell lateral raise, c_54BtU2Cic window 2 | 743bf105 / 11 / 5 of 6 | 5e3368d6 / 1 / 0 of 3 | key_changed |

Hits span different keys in a rolling history of at most six calls. Incline's hit was for 8e8a871f. Lateral's last two generation calls hit 743bf105. Saved-key validation proves output identity only. Current producers must independently derive the key and recheck current gates. Do not infer a warm hit rate, general cache efficiency or fitness for reuse from these counts.

For cache edits, run the matching [checkpoint tests](../tests/test_motion_stage_checkpoints.py) with `.venv-linux/bin/python -B -m pytest -p no:cacheprovider -q tests/test_motion_stage_checkpoints.py -k 'processed_motion_reuse or stage_rejects_modified or bake_checkpoint_restores'` in private scratch via TMPDIR. Expect zero GPU work on processed reuse, a fresh raw gate, misses for mutated or missing outputs, and browser-free valid bake restoration. For model admission use [boundary cache miss](../tests/test_motion_observation_cache.py) and for interval changes use [input identity](../tests/test_motion_input_cache_identity.py).

## Measured quality and resource costs

Local receipt root `/tmp/mwa-stream.ZHb19egT` (R below). Under `R/quality`, `input.sha256` covers both skeletons and two incline full-clip parents. `run-direct` and `direct.py` describe the measurement. Cold incline fit from retained input, verified source evidence and parent, pass zero, one fit, solver cache off, CPU only, one solver core, single-thread math, guarded 6 GiB scope, no swap. Lateral used an already fitted artifact. The QA clock includes incline fit and both validations. Rendering was separate.

| Real work, one observation per side | Before | Integrated |
|---|---:|---:|
| Incline cold fit, seconds | 15.274 | 15.097 |
| Combined QA, seconds | 20.008 | 19.801 |
| QA process peak RSS, KiB | 971408 | 882324 |

The before and final `quality.json` files have identical SHA-256 `be2e58fb697cffb62721fc4c21e0242bf17230634b33f2830deab326536e0e0a`. Incline has 104 frames, pose `055ef5df1c30cf1ac4384e23b40e85f01637a50f634e5c6175ad0f3bb90cb217`, 213 dense families. Lateral has 71 frames, pose `3ba4104373731eceec84ec5d4fd8159d31544016ca0818a4a97043cbaaea3166`, 218 families. Both require 26/26 physical checks, matching clocks and dense margin digests at 16 subdivisions with offsets 0 and 0.5, no failed admission rows, no margins below −1e−8 and successful terminal pre-render gates.

Verify stored evidence independently of generation while R exists.

```bash
.venv-linux/bin/python -B - <<'PY'
from hashlib import sha256
import json
from pathlib import Path
from PIL import Image

q = Path("/tmp/mwa-stream.ZHb19egT/quality")
frame_hashes = {
    "incline": "7ade76492bd2acf934bafe4530ef6444edb55b05523d3dced554b92dd1898126",
    "lateral": "7a9802934026cca74f8e8ccea17a12543199d750883e0cf36c9217d7ef95c85a"
}
for line in (q / "input.sha256").read_text().splitlines():
    expected, path = line.split(maxsplit=1)
    assert sha256(Path(path).read_bytes()).hexdigest() == expected
for version in ("before", "final"):
    root = q / version
    data = (root / "quality.json").read_bytes()
    assert sha256(data).hexdigest() == "be2e58fb697cffb62721fc4c21e0242bf17230634b33f2830deab326536e0e0a"
    for name, result in json.loads(data).items():
        assert result["terminal"] and len(result["physical"]) == 26 and all(result["physical"].values())
        for offset in ("0.0", "0.5"):
            assert result["dense"][offset]["passed"]
        frames = json.loads((root / name / "frames.json").read_bytes())
        assert sha256(json.dumps(frames, sort_keys=True).encode()).hexdigest() == frame_hashes[name]
        assert len(frames) == 48 and frames == json.loads((q / "before" / name / "frames.json").read_bytes())
        for file, digest in frames.items():
            with Image.open(root / name / file) as image:
                assert sha256(image.tobytes()).hexdigest() == digest, file
    print(version, [line for line in (root / "log").read_text().splitlines()
                    if line.startswith(("fit wall", "qualityWall"))])
PY
```

For renderer changes compare the same 16 cursors per view in `quality/render.py` (11 evenly spaced samples before the last frame, last, last + .5, last + .9, 0, 1). Inspect front, side and top in `quality/final/{incline,lateral}/overview.png` across phases and wrap. Historical review still reported the incline side gap. Matching all 96 sampled images preserves that limitation. Inspect any pixel drift in the same browser environment and check continuous playback, support, range, asymmetry and seam before approval. The separate original 120-frame incline preview is not the 104-frame fit. Neither technical gate success nor unchanged samples confer acceptance.

## Controlled scheduler evidence

Under `R/bench` use `compare-integrated.json`, `integrated-identities.json`, `burst-{before,integrated}/metrics.json` and `two-integrated.log`. Use the integrated versions even where the local README describes earlier trials. Real Python service, admission and queue writes, controlled arrivals and **simulated** transport, extraction, fitting and rendering costs. Two machine permits, one heavy lane and one browser worker in the six-request comparison. Wall spans service startup to idle shutdown. Wait sums can exceed wall time. RSS covers the service process only.

| Fixture | Wall seconds | Summed fit wait seconds | Peak RSS KiB | Invariant and progress |
|---|---:|---:|---:|---|
| Six requests, two local expiries | 3.625 → 2.601 | 6.084 → 2.320 | 250316 → 249560 | Same four completions, skull crusher and dead bug retry. 0 → 2 completions by 2 s |
| Six reviews held, nine arrivals | 3.953 → 3.444 | 0.059 → 0.096 | 387004 → 468240 | All 15 complete. Extra reconstructions before release 0 → 6, pending 9 → 3 |

The burst traded **81236 KiB more RSS** and more summed waiting for progress. Require bounded peaks (observed 12 requests, four model calls, one extraction, one fit). With two misses, the simulated cache hit at 0.685 s and lateral completion at 1.213 s fell inside exclusive extraction at 0.361–1.911 s. Assert event order rather than absolute timestamps. This checks scheduling only.

For a future authorized benchmark use fresh private copies, fixed candidate identities, matched warm bytecode, identical capacity and deadlines, and at least three alternating trials per side. Compare median and range, terminal status, retries, queue waits, RSS and whole-scope memory peak separately. Retain the existing desktop limits. Investigate repeatable increases before accepting a speed claim. Single observations provide no noise estimate. Live discovery, shared device load, end-to-end throughput, a cold lateral refit, native hang termination and publication remain unmeasured.
