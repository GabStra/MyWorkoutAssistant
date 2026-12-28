# Does naming the joint help the model read a movement?

**Keep the current publication rules.** The new reader would add 38 false alarms and no correct new diagnosis on the four historical cohorts. It remains a benchmark experiment. No exercise was republished or quarantined.

The declaration reader receives only the joint description. A second request gets the setup and execution with a sorted set of actor names. It sees no claim, side, direction, phase, label or exercise title. The grammar uses first stroke and reversal instead of effort and return. A deterministic comparator still requires matching actor and side, a comparable axis and compatible timing. An unresolved comparison supplies no evidence of safety.

## Historical comparison

The table shows what would happen if each new conflict also triggered review. Of 530 rows, 119 were labelled problematic, 370 valid and 41 uncertain. Uncertain rows are excluded from the detection and false alarm counts.

| Cohort | Existing detections | With new alerts | Existing false alarms | With new alerts |
|---|---:|---:|---:|---:|
| Previous, 296 | 67/70 | 68/70 | 2 | 26 |
| Fresh, 85 | 17/19 | 17/19 | 4 | 9 |
| Holdout, 85 | 18/19 | 18/19 | 9 | 13 |
| Live, 64 | 10/11 | 10/11 | 1 | 6 |
| Total | 112/119 | 113/119 | 16 | 54 |

The only extra flagged issue was the Barbell Atlas Stone Lift. The label concerns a straight shaft lacking a surface for the prescribed bear hug. The reader flagged a flexion versus extension disagreement, mistaking the setup squat for the lifting stroke. This counts as a row hit and a wrong diagnosis. The new reader alone produced 61 alerts, 46 readings with some agreement and 423 unresolved cases. The [earlier transition experiment](../transitions_20261227/README.md) had 48 combined false alarms. Historical runs used different llama.cpp builds.

## Development checks

A short [pilot](pilot/) often returned no motion. Stating the permitted action vocabulary and showing formatted examples raised clean detections from 1 to 7 on the 16 development pairs and from 0 to 4 on the previous 24. Both sets were used in development. On the final development run, the reader still flagged 2 and 7 valid counterparts respectively.

Across the original 24 descriptions and six rewrites per movement, adding the alerts reduced correct classifications from 163/168 to 151/168.

## New blind comparison

An independent author created [24 pairs](blind.json). A second reviewer clarified six before scoring. Each pair shares setup and execution and varies only its declaration. All runs used Qwen3.5-9B-Q6_K on llama.cpp b13735 with thinking disabled, temperature zero, 12 parallel slots and grammar-constrained decoding. The main run took 304 seconds with development results cached.

| Reader | Shared actor on contradictory inputs | Contradictions flagged | Valid counterparts flagged | Contradictions flagged alone |
|---|---:|---:|---:|---:|
| Original | 14 | 5 | 3 | 4 |
| Chronological without actor names | 10 | 4 | 1 | 3 |
| Chronological with actor names | 18 | 9 | 5 | 6 |

The [controlled comparison](ablation.py) holds declaration readings and the chronological prompts fixed. Naming actors made more inputs comparable. It also exposed incorrect motion readings. In F06 the model represented hip rotation as flexion versus extension. In F15 it reversed hand contact. In F20 it inferred knee extension from a maintained straight leg. Thirteen contradictory inputs remained unresolved with names supplied. This small set cannot establish a reliable improvement.

## Does separating setup help?

The [boundary replay](boundary.json) changed only the labels surrounding the same setup and execution text on all 39 additional alerts. The declaration readings stayed identical. The erroneous diagnosis on the stone lift disappeared. Of 38 false alarms, 28 persisted, 6 became unresolved and 4 showed agreement. This selected sample measures sensitivity to the boundary. It cannot establish recall or precision on the full library.

Next, measure actor, axis, phase, direction and static versus moving state against independently annotated source spans. Require the reader to point to the evidence for each claim before allowing a conflict to affect publication.

## Reproduce

From the repository root, verify the saved readings and decisions without a GPU or a response cache.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
f=exercise_libraries/focused_20261227
sha256sum -c "$f/replay.sha256" && sha256sum -c "$f/ablation.sha256"
sha256sum -c "$f/results.sha256"
.venv-linux/bin/python "$f/verify.py"
```

With a matching local server on port 18936, run benchmarks/exercise_generalization/focused_benchmark.py 18936, then ablation.py 18936 and boundary.py 18936 from this report folder using the same project root and Python path. These commands reuse the local response cache. The [original reader snapshot](original.py) matches the hash in the previous benchmark manifest before grammar parameterization.


## Simplified implementation

The original experiment manifest (frozen.sha256) identifies the pre-refactor source. Use replay.sha256 for the shared implementation. Both readers now use the same request scheduling, comparison and reporting code. The focused reader supplies its own prompt, phase vocabulary and actor selection. A replay from the local cache reproduced all saved reports byte for byte. The generator and wording benchmark also share the same three-stage catalogue review. The optional experiments do not decide publication.
