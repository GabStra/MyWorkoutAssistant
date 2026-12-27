# Exercise generalization benchmark

Run from the repository root with the project Python environment. The benchmark never publishes definitions. The [frozen report](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/report.md) includes decisions for every paired mutation and novel live entry. The adjacent decisions.json includes the complete grades, controls, excluded variants and historical records.

## Reproduce

1. Run `.venv-linux/bin/python benchmarks/exercise_generalization/benchmark.py` to validate the saved inputs and regenerate Markdown and JSON offline. No provider or temporary cache is needed.
2. Run `.venv-linux/bin/python benchmarks/exercise_generalization/evaluate.py` for the optional exact pipeline replay. This additionally requires the original local response caches in /tmp. It fails on cache misses or validator drift.
3. Run `.venv-linux/bin/python -m pytest -q tests/test_exercise_generalization.py` for the split and metric checks.

## Compare a future validator

1. Run `.venv-linux/bin/python benchmarks/exercise_generalization/evaluate.py --live-output /tmp/exercise-candidate` with a **new** directory. This makes live calls for the same 91 prospective definitions. The runner passes only movement definitions and equipment into the production screen and audit. Inventory capability removals use separate copies. Controls and mutations run in different batches.
2. Run `.venv-linux/bin/python benchmarks/exercise_generalization/benchmark.py /tmp/exercise-candidate` to export live and paired reason-tasks.json. Review independently without knowledge of the version. In each folder save grades.json as an ordered array of objects with key, boolean match and a nonempty note. Accept at least one specific matching defect or its direct physical consequence. A generic inability to validate, a different issue, or a nonspecific equipment warning does not qualify.
3. Rerun step 2 for the report. Compare detection, valid flags, review burden, explained detection and paired flips. Historical reference scores are fixed, not a rescore of the candidate. Treat model sampling variation as a source of noise. Use repeated trials before attributing small differences to code.

## Design

The exposure pool contains the original 569 and 370 prior drafts. Movement groups use broad name and metadata patterns. Equipment identity uses the primary ID and sorted accessory IDs. Unknown family labels stay unknown. Family and equipment novelty refer to this recorded pool only. The five family pairs span three groups and introduce gear-free work. The four equipment pairs cross two familiar tasks with two unfamiliar combinations. Support and attachment mutations test linked accessories and explicit inventory capabilities separately.

The original run used generate.py and synthetic.py to populate the frozen directories. These are capture scripts for this baseline. For a new prospective test use a new directory and cache, extend the exposure pool to include these drafts, freeze the inputs, and obtain new blind labels before inspecting outcomes. Do not reuse the existing report as independent evidence after tuning on these examples.

Human-readable expectations, reviewer judgments and novelty decisions stay outside the validator. Reviewers were AI agents. No hardware trials were conducted. The live sample is small and the synthetic defects are deliberately balanced against valid controls. Do not pool their rates into a population estimate.

## Resistance layer comparison

Run `.venv-linux/bin/python benchmarks/exercise_generalization/force_score.py` and `.venv-linux/bin/python benchmarks/exercise_generalization/force_transfer.py` from the repository root for offline comparison using the stored upstream observations. Both scripts validate replay against the independent run. The fresh sample came from force_generate.py and the separate blind challenge from force_transfer.py with --live. These capture commands use the configured provider.

The [comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/force/report.md) covers the earlier 852 scored definitions and 58 fresh definitions. The [blind test](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/force/transfer/report.md) has its own 12 pairs, including two unusable controls. Only ten pairs contribute to the clean comparison.

The layer uses qualitative body-relative directions. Positive external work is compatible with assisted and eccentric motion. Unknown axis, anchor, lever or contact information limits what can be inferred. No numeric loads, measured joint moments or safety certifications are implied. The audit never changes publication eligibility.

The first freeze preceded both independent tests. A regression test subsequently revealed that splitting on every conjunction could drop part of an oblique anchor direction. The final change preserves that qualifier. The stored parser diff records the only validator change after the freeze. Replaying all 1,044 upstream rows preserved every status and reason. Two earlier records changed internal direction evidence only. Both independent runs reproduced exactly. The baseline evaluate.py command without arguments intentionally checks the earlier validator hash and requires the original implementation to replay that version.

## Structured discovery

Use `--structured-discovery` or `structured_discovery=True` for experimental equipment-scoped generation. Existing catalogue seeds, retained definitions and targeted candidates keep their existing workflows. New proposals select physical fields and equipment roles. Code derives contact counts and travel, checks the complete plan, and binds it to the rendered name and cues. A separate review checks fidelity. The coverage report keeps proposed and rejected counts, rendered plans and links to definition IDs.

Run `plan_score.py` and `plan_mutations.py` in this directory with the project Python from the repository root for offline scoring. `plan_generate.py` uses the configured provider and resumes its stored sample. A new blind sample needs a separate output directory, exclusions covering all earlier drafts, and fresh independent quality and novelty labels before scoring.

The [holdout report](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/holdout/report.md) follows [pilot one](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/report.md) and [pilot two](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/final/report.md). Across seven scopes the holdout produced 67 proposals, 19 validated plans, 11 accepted descriptions, five drafts and four scored definitions. One lost primary target confirmation. Unexpected proposal fields accounted for 22 rejections. All four scored definitions used paired dumbbells and a bench. Both novel definitions had problems. The [mutation checks](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/holdout/plan-mutations.md) cover only the constraints exercised by these controls. A direction computed from a proposed anchor does not establish that the written movement follows that direction.

The holdout used explicit structured discovery. The [post-run change](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/holdout/opt-in.diff) keeps that path opt-in for normal use. The frozen generator hash predates this default change.

### Independent reconstruction

Structured discovery now sends only the setup and execution cues and a fixed vocabulary to a separate model call. It compares reconstructed contacts, support roles, loaded phase, travel and joint actions with the physical plan before the existing fidelity review. Endpoint geometry is checked when the observed elbow or knee flexes or extends. Missing or contradictory evidence can withhold an exercise. The same provider handles both calls, so their errors may be correlated.

Run `.venv-linux/bin/python benchmarks/exercise_generalization/reconstruct.py` from the repository root for offline comparison. The first ten pilot exercises lack the required plane field. Seven later cases have complete plans. The [fresh replay](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/endpoints/report.md) checks that the original and revised runs used identical plans, renderings and reconstructed observations. The live harness uses `plan_generate.py --reconstruct` and resumes the stored replay. Use a separate output and cache for another independent generation.

### Uncertainty and rechecks

Flagged structured descriptions receive one additional blind reading in a separate request. Both readings use the same provider. A repeated concrete mismatch can reject a description. Unresolved or conflicting evidence stays in the scope's `needsReview` list and cannot be published. A corrected interpretation still needs fidelity review and all downstream checks. Missing equipment ratings are handled separately by the shared support checks.

Run `.venv-linux/bin/python benchmarks/exercise_generalization/uncertainty.py` for the [offline comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/endpoints/uncertainty/report.md). It verifies the recent production candidates against the frozen descriptions, plans, observations and labels. Earlier cases have stored second readings. The live harness `plan_generate.py --uncertainty` resumes the controlled run. These are development samples, not a new independent estimate of generalization.

### Fresh uncertainty benchmark

The [fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/fresh/report.md) used the same seven scopes and a separate empty response cache. Two interrupted scopes resumed with completed responses preserved. The validator and input library were frozen before generation. Quality and novelty were assessed separately on all reconstructed descriptions, including those withheld. The earlier and revised reconstruction decisions share the same first reading.

Run `.venv-linux/bin/python benchmarks/exercise_generalization/fresh_score.py` from the repository root to verify the recorded decisions offline. The `plan_generate.py --fresh` command resumes this sample. It does not create another independent sample after completion.

### Constraint-driven structured discovery

The experimental `--structured-discovery` path composes action directions with compatible postures, grips, supports and load sources. It validates each option before exposing a bounded, round-robin subset to the model. The only permitted response is a selection of local option IDs. Unknown IDs, duplicates and attempts to supply physical fields cannot reach rendering. Selection still requires interpretation of movement novelty, and rendered instructions still go through reconstruction, support and fidelity checks.

The options describe plausible qualitative mechanics. They do not model measured joint angles, individual loading capacity or exact effective body mass. Dynamic body-weight estimates use coarse moving-segment fractions. The search space excludes unmodeled contacts and is intentionally incomplete. Option counts are neither counts of distinct exercises nor safety certifications.

From the repository root, use `.venv-linux/bin/python benchmarks/exercise_generalization/constraint_checks.py` to rebuild the option space and run single-change contract checks. Use `.venv-linux/bin/python benchmarks/exercise_generalization/fresh_score.py --constraints` to rescore the independent judgments offline. The live harness `plan_generate.py --constraints` resumes the isolated sample. Its initial run used a separate empty cache and excluded the prior fresh descriptions as well as earlier history. The samples have different candidate mixes, so comparisons are descriptive.

### Shared contact and direction conventions

The structured engine and its blind reconstruction use the contact definitions and signed axes in `exercise_library_generator_pkg/physical_frame.py`. A support occupies hands separately from a primary grip. Only a cable uses an anchor. The anchor vector points from the resistance contact toward the pulley. A planned direction must be present in the observed displacement. Mixed signs of external work cannot establish resistance without component magnitudes. Anatomical planes remain relative to the torso.

Run `.venv-linux/bin/python benchmarks/exercise_generalization/shared_score.py` from the repository root for offline verification. The paired evaluation uses the original 35 constraint-driven descriptions and 17 earlier descriptions, including withheld entries. It reuses their independent labels, plans and first-generation wording. The stored second readings are blind to the plans. The earlier reconstruction and uncertainty benchmarks explicitly request their original prompt for replay. The shared evaluation measures reconstruction and does not rerun publication.

### Kinematic checks

The structured path derives a cable's vertical force component separately from horizontal offset when the instructions establish endpoint order. It retains the original readings alongside projected evidence. Racked axial loads use shoulder contact separately from hand-carried loads. Additional review checks cover changes in rigid grip span, fixed endpoints of articulated limbs, support reach and simultaneous joint actions. These checks use qualitative geometry and English cues. They do not measure limb lengths, joint angles, force magnitudes or individual equipment fit. No exercise names or case IDs enter these checks.

From the repository root, run the following with the project Python.

1. `.venv-linux/bin/python benchmarks/exercise_generalization/kinematic_score.py` compares the same 52 frozen descriptions, plans, gear and blind observations. The original racked plans remain unchanged for this comparison.
2. `.venv-linux/bin/python benchmarks/exercise_generalization/constraint_checks.py --kinematics` regenerates the new option space and runs single-change checks. Without the flag it checks the earlier contact convention against the original sample.
3. `.venv-linux/bin/python benchmarks/exercise_generalization/fresh_score.py --kinematics` verifies the separate 31-description sample and compares the two validators on identical observations. The live harness `plan_generate.py --kinematics` resumes its saved run. No library is published.

The fresh sample had seven descriptions independently labeled valid and novel. Six passed reconstruction. The fidelity check withheld one, and five lacked independently confirmed planning cues. The remaining novel valid description was withheld during reconstruction. The three downstream audits were all repeats. Historical novelty was assessed from the available names and equipment, which may omit setup details.

[Paired replay](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/kinematic_replay/report.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/structured/kinematics/report.md)

### Downstream review

Run `.venv-linux/bin/python benchmarks/exercise_generalization/downstream_replay.py` to verify the 31 frozen reconstructions, compare review outcomes by plan identity and check retained cues against their original text and individual decisions. The optional `--live` mode uses the saved API cache and calls the model for changed requests. Downstream batch composition and responses can vary.

Planning records a decision for setup, execution and joint action in `review_receipts`. Rejected fields stay absent. Run `.venv-linux/bin/python benchmarks/exercise_generalization/hold_replay.py` to isolate the stationary hold check on the intermediate sample with frozen model observations.

[Downstream comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/downstream/final/report.md)

### Cues compiled from physical plans

Structured discovery compiles setup, execution and joint action before requesting a name. The naming model can omit a slot. It cannot change the instructions. The compiler uses a finite vocabulary of joint actions, contact roles and phases. A valid string does not prove a joint is loaded or the name is accurate.

1. Run `constraint_checks.py --kinematics` to compile the entire inventory space and check display-name independence alongside contract mutations.
2. Run `cue_replay.py` to compare the original downstream run to the same selections with compiled cues. Match on full plan and inventory scope. Count missing and newly described plans separately. Independent reviewers saw the new descriptions without audit outcomes.
3. Run `cue_fresh_score.py` to replay the independent sample. The live commands `cue_replay.py --live` and `plan_generate.py --cues` resume isolated caches. Score only the exact descriptions reviewed. A changed sample needs new blind labels.

[Paired comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/cues/paired/report.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/cues/fresh/report.md)

### Load transfer, name claims and support evidence

The structured path withholds plans with unresolved transfer or grip clearance before naming. It checks explicit claims in names against the plan and cues. A missing bench role may be recovered from affirmative setup text. Explicit disagreements and raw observations are retained. Historical compiler outputs are checked against their original compilation receipts. New generations are also recompiled.

1. Run `transfer_replay.py` to recheck all 73 previous descriptions against unchanged readings and independent labels. This isolates the decision rules from generation changes.
2. Run `transfer_pair.py` for the live comparison on the original 43 selections. Use `--live` to resume the isolated run. The grip-count check was added after the initial live comparison and tested against the same descriptions. Labels are reused only when every blind record matches.
3. Run `cue_fresh_score.py --transfer` for the separate generation excluding both prior samples. The live harness is `plan_generate.py --transfer`. Novelty is judged against historical names, which may omit setup details.

[Frozen reconstruction](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/transfer/report.md) · [Live comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/transfer/checked/report.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/transfer/fresh/report.md)

### Mechanical novelty

Structured discovery groups options within a primary equipment scope before applying the selection limit. It compares retained definitions using equipment-constrained model matches with a separate confirmation. Structured history can also exclude previously attempted mechanics. Prior names without equipment bindings can inform the request but cannot independently veto a movement. Matching is conservative and does not guarantee novelty. Setup and load differences may be real or merely different wording.

1. Run `novelty_replay.py` to test the previously assessed 20 descriptions without indexing their own runs. The optional `--live` flag populates missing model evidence.
2. Run `novelty_coverage.py` to rebuild every option, match, selection and signature from the current solver, library and recorded model decisions.
3. Run `cue_fresh_score.py --novelty` to check the separate 38-description sample. The live harness `plan_generate.py --novelty` resumes its isolated run. The same descriptions were reviewed independently before scoring. The name comparison runs after reconstruction and before emission.

[Coverage](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/novelty/coverage.md) · [Historical comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/novelty/report.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/novelty/final/report.md)

### Expanded mechanical plans

The production solver retains the original options and adds bounded, composable variations. Linked efforts share the grip and a compatible handoff position. Diagonal cable efforts specify two signed components. Offset loading is relative to the working foot. New supports include half kneeling, sitting on the floor with legs extended, hand and knee support on a bench, and elevated hand support. The original benchmarks reconstruct their original space with `expanded=False`.

1. Run `expanded_checks.py` to validate all plans, recompile cues, verify the original subset and challenge the new constraints.
2. Run `cue_fresh_score.py --expanded` and `novelty_coverage.py --expanded` to reproduce the independent assessments, blind readings, coverage and outcomes. The live harness is `plan_generate.py --expanded`. It resumes the isolated generation using earlier names and structured records.
3. Run `offset_probe.py` to replay the separate blind reconstruction of offset options skipped by live selection. These cases are excluded from final audit totals. The optional `--live` flag populates missing observations.

[Expanded coverage](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/expanded/coverage.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/expanded/fresh/report.md)

### Phase-by-phase reconstruction

Production checks each effort, return and hold for joint motion, load travel and maintained contact. Adjacent joint states must agree and the final state must close the loop. These are qualitative readings of written cues. They do not measure trajectories or clearance. Earlier benchmarks retain their original reconstruction format.

1. Run `phase_pair.py` to compare both readers on the same 53 descriptions and plans. Use `--live` to populate missing observations. Downstream audit judgments can vary across runs.
2. Run `cue_fresh_score.py --phases` to replay the separate 19-description sample. Use `plan_generate.py --phases` to resume live generation.
3. Run `phase_checks.py` to challenge clean readings with contact loss, reversed travel, missing joint motion and truncated sequences. These synthetic checks measure sensitivity to those changes only.

[Paired comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/phases/verified/paired/report.md) · [Fresh generation](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/phases/verified/fresh/report.md)

### Novelty-first discovery

Production ranks mechanically uncovered options by gaps in prior joint actions and loading, preserving uncertain matches as a lower priority. A second screen compares each proposed description with up to 12 similar historical names before reconstruction. A hold is recorded separately from confirmed coverage. A positive difference still has to pass the existing physical, alias and audit checks.

1. Run `contrast_replay.py` for retrieval and `contrast_pair.py` for cached decisions on the same 72 earlier descriptions. Use `contrast_pair.py --live` to populate missing decisions. This isolates the screen from changes to the selector.
2. Run `plan_generate.py --contrast` to resume the isolated seven-scope generation. Run `contrast_blind.py` to shuffle all screened cases. Review only `screen-blind.json` and `history.json`, including cases the screen held, and save independent judgments in `screen-answers.json`.
3. Run `contrast_blind.py --join`, then `cue_fresh_score.py --contrast` (add `--labels` with the generated answers.json path on first scoring) and `novelty_coverage.py --contrast` to verify the cached production decisions.

[Paired results](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/contrast/paired/results.json) · [Coverage](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/contrast/coverage.md) · [Fresh audit](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/contrast/fresh/report.md)

### Physical comparison of tentative repeats

A held description can return to reconstruction when the closest same-equipment plans disagree on a material aspect of the task. The engine compares bearing surfaces, constrained bases, force path, working limbs and ordered actions. A lone stance change is insufficient. Confirmed library matches can provide structured comparisons when prior generation records are absent. An independent judgment must cite a difference shared by the nearest alternatives. Existing alias, reconstruction and approval checks still apply.

1. Run `delta_pair.py` to replay the 91 development cases from the three earlier samples. Only history available at the time of each sample is used. Add `--live` to populate missing judgments.
2. Run `plan_generate.py --delta` to resume the isolated generation using all 19 screened contrast cases as additional history. Use `contrast_blind.py --delta` for the shuffled review and `contrast_blind.py --delta --join` to bind answers to the original screened cases.
3. Run `cue_fresh_score.py --delta` and `novelty_coverage.py --delta` to verify the final audit and replay production decisions. The first, less restrictive comparison reopened eight historical repeats. The verified run uses the same fresh proposals and independently reviewed descriptions with a stricter requirement for supporting evidence.

[Paired comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/delta/paired/report.md) · [Fresh screening](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/delta/verified/coverage.md) · [Downstream audit](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/delta/verified/fresh/report.md)

### Joint coordinates, muscle attribution and bearing contacts

The phase reader distinguishes ankle and wrist positions from elbow and knee shapes. Explicit balance contact can fill an omitted hand count. The novelty comparison separates weight-bearing hands from grips and light balance. A conflicting label can be corrected once before screening, with the original plan and instructions fixed. Each linked effort receives a separate direct-muscle assessment. The combined profile must cover both primary targets.

1. Run `bearing_pair.py` for the preceding 22 descriptions. It compares physical identities without using the display name and replays the final execution audit from saved calls. The original execution receipt retains the disputed hand count. The verified execution file records its resolution using explicit opposite hand assignments, the equipment constraints and the independent contact reading. Use `--live` to populate missing upstream evidence.
2. Run `plan_generate.py --bearing` to resume the fresh generation. The previous 22 screened descriptions are included in history. Run `contrast_blind.py --bearing` to prepare all screened descriptions for independent assessment. Save the answers as `screen-answers.json` in the same folder.
3. Run `contrast_blind.py --bearing --join`, `cue_fresh_score.py --bearing` and `novelty_coverage.py --bearing`. The latter replays the production selection, novelty and reconstruction decisions from cached calls. The older samples retain their original prompts.

[Same-plan comparison](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/bearing/final/paired/report.md) · [Fresh screening](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/bearing/coverage.md) · [Fresh audit](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/bearing/fresh/report.md)

### Orientation, load transfer and joint paths

The historical comparison keeps the same 36 names, equipment bindings, selected plans and original independent labels. The initial naming and novelty steps use concise cues. The compiler expands the execution wording before blind physical reconstruction. The report identifies revised wording. A complete repetition may describe consecutive intervals on one axis through neutral. Both intervals, direction, phase, contact and continuity still need to pass.

Support review separates a change in bearing angle from a change of surface at the same angle. It checks rigid-load clearance, asymmetric cable loading and shared versus independent loads against scoped history. Unsupported categories stay held. A general retry on malformed categories allowed five labeled repeats through the audit. Treating them as uncertain and reopening them also approved an uncertain repeat. The conservative policy approved one labeled repeat and held a prior valid approval. These are development comparisons, and individual downstream judgments can change with batch composition.

1. Run `orientation_pair.py` to reproduce the same-plan comparison, cached reconstruction and final audit. Use `--live` to populate missing responses. The comparison uses the application’s canonical name mapping for emitted definitions.
2. Run `orientation_controls.py` for the older hold check. The tool selects only eligible additional support comparisons from the 113 earlier records. It does not reclassify all 113.
3. Run `orientation_pair.py --live --fresh` to resume the independent sample. Use `contrast_blind.py --orientation` to prepare all screened descriptions. Save independent answers in `screen-answers.json`, then run `contrast_blind.py --orientation --join`, `cue_fresh_score.py --orientation` and `novelty_coverage.py --orientation`.

[Paired decisions](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/orientation/checked/paired/report.md) · [Fresh screening](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/orientation/checked/coverage.md) · [Fresh audit](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/orientation/checked/fresh/report.md)

### Disputed physical evidence

The generator records the original objection, computed facts, quoted evidence and both classifications when it reconsiders a decision. A single unresolved objection, conflicting classifications, unsupported evidence or a deterministic cue conflict preserves the hold. Two requests to the same model can share errors. The model still judges whether the actual wording supports the physical assumptions.

For conflicting reconstructions, only uncorroborated, disjoint errors with maintained contact qualify for a second pair of blind readings. Both must pass the full checks. A stationary joint can be omitted from one trajectory only if its state is constant throughout the other. The full alias check still sees previously recovered proposals.

1. Run `evidence_pair.py` for offline verification of the frozen controls and production outputs. It compares all screened candidates, including holds, and replays discovery, planning, mechanics and execution from cached responses. Use `--live` to populate missing production outputs.
2. Run `contrast_blind.py --evidence` to shuffle all fresh cases. Assess only `screen-blind.json` and `history.json`, saving judgments to `screen-answers.json`. Run `contrast_blind.py --evidence --join`, `cue_fresh_score.py --evidence` and `novelty_coverage.py --evidence`.
3. Compare the [fixed wording](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/evidence/checked/final/report.md), [production wording](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/evidence/production/final/report.md), [holdout](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/evidence/production/holdout/report.md) and [fresh screen](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/evidence/production/coverage.md). Candidate identities stay fixed within each paired comparison. Batch membership and subsequent model judgments can change.

### Isolating downstream reviews

Structured generation uses one exercise per definition, muscle, feasibility, planning, mechanics and execution request. Worker limits still control parallelism. Discovery retains the shared candidate context for selection, novelty, aliases and reconstruction. In an exploratory run, isolating discovery as well admitted four independently labeled repeats on the 16-case sample. The original grouped run admitted one. The final implementation keeps the discovery comparisons intact.

1. Run `isolation_pair.py` for offline verification of all four samples. With `--live` it populates missing production responses. Individual sample arguments are `paired`, `holdout`, `repeat` and `fresh`.
2. Run `contrast_blind.py --isolated` to prepare all fresh descriptions. Review only `screen-blind.json` and `history.json`, then save `screen-answers.json`. Run `contrast_blind.py --isolated --join`, `cue_fresh_score.py --isolated` and `novelty_coverage.py --isolated`.
3. Check each sample's `stability.json`. The replay compares complete planning, mechanics and execution requests and decisions after reversing the order and processing each exercise alone. The generator also replays with one worker and a different requested definition batch size. Cache replay tests input stability. A new model response to identical input can still differ.

| Fixed sample | Candidates | Valid novel passes before | Valid novel passes after |
|---|---:|---:|---:|
| [Original](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/isolated/verified/paired/report.md) | 36 | 5 | 8 |
| [Holdout](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/isolated/verified/holdout/report.md) | 27 | 3 | 2 |
| [Previous fresh run](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/isolated/verified/repeat/report.md) | 16 | 1 | 0 |

All three comparisons use the same equipment, selected plans, names, cues and historical exclusions as their respective controls. The [new sample](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/isolated/verified/coverage.md) adds all 16 previous descriptions to history. Its [audit](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/isolated/verified/fresh/report.md) covers the eight cases admitted by discovery. Independent labels cover all 21 cases.

### Comparing normalized physical tasks

Structured generation compares validated plans after equipment scopes merge and before definition emission. The comparison uses the force source, coupling, contact, movement, working side, joint axis, loading path, support and ordered phases. A braced, seated distal-arm isolation can share the same seat despite a different backrest setting. A bilateral fixed-upper-arm isolation may use a shared or paired free load. The comparison preserves independent motion, rigid implements, wrist clearance, linked efforts and torso-bearing angles. A broader trial that merged every seated angle and free-load count also matched four independently novel candidates.

The CLI reads the accompanying `.coverage.json` when using `--base-library` with structured discovery. Only retained IDs with matching names, equipment, validated plans and unchanged compiled cues supply evidence. Older libraries without plan receipts retain the existing checks. The output coverage report records the original and matching plans in `normalizedMatches`. Matches are held from new emission. Existing definitions are preserved.

1. Run `isolation_pair.py --normalized` to replay the [36](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/paired/report.md), [27](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/holdout/report.md), [16](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/repeat/report.md) and [21](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/previous/report.md) fixed cases and the new sample. Add `--live` to populate missing responses.
2. Run `contrast_blind.py --normalized` for the fresh blind sample. After independent classification, run `contrast_blind.py --normalized --join`, `cue_fresh_score.py --normalized` and `novelty_coverage.py --normalized`.
3. Compare the [fresh screen](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/fresh/report.md) and [selection coverage](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/normalized/coverage.md). All ten fresh cases stopped before the new comparison, so the fresh run supplies no evidence about its precision.

### Reconsidering novelty holds

Run `isolation_pair.py --recovery` for the five fixed cohorts (110 descriptions) and a fresh sample. Use `--live` to fill missing responses. For a new sample, run `contrast_blind.py --recovery`, obtain independent labels, then run `contrast_blind.py --recovery --join`, `cue_fresh_score.py --recovery` and `novelty_coverage.py --recovery`. Use `--normalized` for the preceding control.

The original screen records each reconsideration in `recoveryReview`. Opposite force and travel components or a changed torso frame with different loading and implement coupling can reopen a hold. Reopened descriptions still undergo reconstruction, alias review, normalized matching and downstream validation. The fixed replay reopened five holds and gained two valid novel approvals with no additional repeats. None of the eight fresh descriptions triggered reconsideration, so this sample cannot measure how well the rule generalizes.

### Historical setup evidence

For structured discovery with a base library, supply one `--discovery-archive FILE` per reviewed library or raw inventory candidate cache. The generator leaves retained definitions unchanged. It records source indices, definition bindings and disagreements in `historicalEvidence` in the coverage report. Reviewed inferences must validate against both definitions and current equipment. Drafts must pass candidate validation and match one retained configuration, category and body-weight percentage. Conflicting setup requirements are withheld. Pulley and bench capabilities describe possible setups and cannot establish the exact motion.

Only alias confirmations with extra evidence receive a second review. Opposing verdicts go to `needsReview` and block emission without claiming a confirmed duplicate. No evidence is promoted to a validated physical plan.

Run `history_replay.py` to reproduce the [six comparisons](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/summary.json) and [active inventory evidence](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/active-evidence.json). Add `--live` only to populate missing responses. The comparison reuses the 110 fixed descriptions and last eight unseen descriptions. It compares screens, alias citations, emitted definitions and physical plans. The last eight had no applicable archive evidence.

### Reconstructing legacy geometry

Structured incremental discovery records seven attributes per retained definition in `legacyPhysics`. Each includes a value, a source-based confidence label and the observations behind it. Confidence is qualitative. A validated plan, explicit wording, independently reviewed inference and draft requirements have different evidentiary weight. Missing and contradictory attributes stay unset. A missing bench ID does not imply an unsupported body position.

Alias checks record `legacyComparisons` for identified legacy citations. A non-draft contradiction blocks definitive duplicate classification and keeps the candidate under review. Partial matches cannot authorize emission. The comparison never inserts inferred geometry into the normalized plan index.

Run `history_replay.py` to regenerate the [attribute coverage and disputed comparisons](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/reconstruction/report.md). The replay uses the same archived inputs and cached responses as the preceding comparison. It checks the original screen and citations and reports whether definitions and physical plans changed.

### Blind model estimates

With structured discovery and a base library, use `--infer-legacy` for two separately prompted calls per batch of 18 retained definitions. Use `--legacy-estimates FILE` to reuse the saved estimates or a previous coverage report. Both passes see only names, primary implement types and accessory names. The coverage report preserves request digests, slots and separate readings in `legacyEstimates`. The two passes use the same model and can share errors.

Consensus is advisory. Values appear under `legacyPhysics[id].estimates` and in `legacyComparisons` for review. They do not change the physical evidence, normalized plan index or approval decisions. Unknowns, conflicting observations, multiple reviewed actions and invalid directions cannot become confirmed facts.

Run `legacy_estimates_run.py --live` to populate missing cached responses for the active snapshot. Omit `--live` for offline reproduction. Run `legacy_estimates_score.py` to compare against withheld reviewed attributes and replay all six cohorts. The [report](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/reconstruction/blind/report.md) separates reference matches from estimated coverage.

### Blind pulley height and load travel

Run `geometry_blind.py` for offline replay or add `--live` to fill missing responses. The benchmark revalidates archived single-effort cable and free-weight plans, removes directional setup modifiers from titles and groups identical inputs before either pass. A reference with no vertical cable component cannot establish pulley height. Conflicting references for one visible input are excluded per attribute. A diagonal requires all travel components.

The [geometry results](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/reconstruction/blind/geometry/report.md) separate prior execution passes from the larger pool of solver-valid plans. Compare both coverage and correctness with the majority class. The large pool includes rejected drafts.

### Solver-constrained legacy geometry

Structured incremental generation records `effortGeometry` in the coverage report for eligible weight exercises. The existing solver supplies possible single-effort paths for the same implement, accessory IDs and known physical attributes. Timed work, conflicting attributes and known multi-stage or multi-plane actions are skipped. A unique value is conditional on the enumerated domain. Missing supports, draft setup hints and incomplete historical titles cannot establish an actual movement.

Use `--resolve-geometry` to ask two separate model passes about ambiguous options only. Each option links a pulley height, full travel vector and compatible movement patterns. Only agreement on the same valid option contributes a model estimate. A null height remains unspecified. All estimates are advisory and cannot confirm duplicates or release holds. The existing `--infer-legacy` option still runs the broader blind attribute review independently.

Run `geometry_blind.py --solver` for the [paired geometry benchmark](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/reconstruction/blind/geometry/solver/patterns/report.md), `legacy_estimates_run.py --solver` for active definitions and `history_replay.py --solver` for [production replay](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/archive/verified/reconstruction/blind/solver/patterns/summary.json). Add `--live` to populate missing replies. The solver and the benchmark share a plan vocabulary. Recovery of the encoded reference is not independent proof of biomechanics.

### Fresh generation with deterministic geometry

Run `plan_generate.py --solver` to generate or resume the [isolated fresh sample](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/solver/fresh/report.md). It uses the curated active library, all previous cohorts through recovery, and default deterministic geometry. The run binds the base library, inventory and history to their digests.

Run `contrast_blind.py --solver` and independently classify every item in `screen-blind.json` against `history.json` before reading validator outcomes. Once `screen-answers.json` is ready, run `contrast_blind.py --solver --join`, `cue_fresh_score.py --solver`, `novelty_coverage.py --solver` and `isolation_pair.py --solver`. These replay the saved responses without additional model calls. The sample measures discovery after extensive exclusions. It cannot isolate the effect of the geometry change.

### Stance equivalence and family coverage

Run `isolation_pair.py --solver` to replay the frozen 13 proposals against the current final merge. It checks that the original scope decisions are unchanged, that each new hold is an independently labeled repeat differing only in standing versus kneeling, and that every other definition and plan is preserved. The original report remains the pre-change control. See [paired matches](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/solver/fresh/stance-matches.json). Run `isolation_pair.py --recovery` for the preceding 118 descriptions.

Run `family_coverage.py` for the [pattern coverage report](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/solver/families.md). It counts proposals before validation, validated plans with compiled cues and transfer checks. A second inventory adds modeled support and cable capabilities in memory. Counts measure generation coverage, not the feasibility of individual exercises.

### Rotation, anti-rotation and loaded carries

Run `family_coverage.py` to enumerate the [current movement patterns](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/families/families.md) and write `families/plans-blind.json` with the additional plans and compiled cues before selection. This file is separate from the screened sample.

Run `plan_generate.py --families` to generate or resume the [targeted cohort](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/families/fresh/report.md) against the active library and history through all 13 prior solver cases. Run the blind review and scoring steps above with `--families` in place of `--solver`. The [coverage table](../../exercise_libraries/incremental_20261226_vbf6j5/quality-audit/contracts/constraints/physics/reconciled/generalization/families/coverage.md) counts the options offered, selected, screened, reconstructed and passed per pattern. If selection is empty, the run cannot assess downstream accuracy. Older cached controls omit the newly introduced proposals to preserve their original option sets.

## Wording consistency

The [frozen wording suite](../../exercise_libraries/consistency_20261227) uses 24 selected movements from the independently reviewed 73-row generation. It deliberately includes failures. It does not estimate library-wide prevalence. Run from the repository root with the project environment.

```bash
export PYTHONPATH=benchmarks/exercise_generalization:.
suite=exercise_libraries/consistency_20261227
python "$suite/before.py" source a b repeat c
python benchmarks/exercise_generalization/consistency.py "$suite" replay source a b repeat c
python benchmarks/exercise_generalization/score_consistency.py "$suite/baseline"
python benchmarks/exercise_generalization/score_consistency.py "$suite/replay"
HF_HUB_OFFLINE=1 python benchmarks/exercise_generalization/wording_similarity.py "$suite"
```

The runner replaces only setup, execution and joint text. It preserves nulls and all metadata. Separate single-row audits exclude neighbor and batching effects, so duplicate detection is outside this test. Each original and both independently authored rewrites share a reference verdict. The repeat uses separately sampled responses to identical requests. Wording C was written after the changes and is scored separately. Replays use saved model responses by default. Only `--live` can request missing responses. Use a new stage name when evaluating changes.

The primary measure is correct verdicts across all three descriptions. Agreement alone includes consistently wrong decisions. Both REVIEW and REJECT count as flags. The output also preserves exact status, reasons, stage transitions and the identical-input control. A flag can still have an incorrect explanation. The four historical sets independently check diagnosis accuracy.

The retrieval experiment uses cue text only. It compares token Jaccard similarity, cosine similarity from the existing pinned local model and their unweighted sum. Contrast pairs change one physical detail. A tie counts against the retriever. No similarity threshold authorizes a merge or overrides a physical rule.

### December 27 run

The [baseline](../../exercise_libraries/consistency_20261227/baseline/scores.json), [first revision](../../exercise_libraries/consistency_20261227/final/scores.json) and [current revision](../../exercise_libraries/consistency_20261227/resolved/scores.json) use the same response caches. The 24 movements comprise 13 independently labelled issues and 11 acceptable controls. Two wording reviews corrected grip width and standing posture in A, then shoulder motion and knee position in C. No verdicts were relabelled.

| Measure | Baseline | First revision | Current revision |
|---|---:|---:|---:|
| Same verdict across original, A and B | 19/24 | 23/24 | 23/24 |
| Correct across all three | 15/24 | 23/24 | 23/24 |
| Descriptions classified correctly | 54/72 | 71/72 | 71/72 |
| Changed on identical-input repeat | 2/24 | 1/24 | 1/24 |
| Correct on C | 15/24 | 17/24 | 20/24 |
| Changed on C compared with original | 4/24 | 7/24 | 4/24 |

Only the first revision tested C blind. The current revision used C to diagnose the loss of corroborated support and load evidence. The 20/24 score is a regression result. C still misses two joint claims and raises two false alarms. The same-input repeat is one draw per movement, so it cannot isolate an exact causal effect of phrasing.

- The original review discarded a positive support reading when confirmation was empty. C record 37 still had a fixed hand on a bench in the physical model and one assisting hand in the contact reading. Requiring corroboration restores the missing capability warning. In record 16 a lifted, freely moving bar was instead treated as a fixed hanging support. The resolver now distinguishes those roles while preserving a separate hanging contact.
- For C record 32 one reader counted a pair while the linked gear, execution profile and active arm established a single non-shared load. The count from the linked inventory now participates directly in checking the bilateral demand.
- [Retrieval](../../exercise_libraries/consistency_20261227/similarity.json) found 44/48 sources with either individual method and 47/48 with both. The combined score still tied or preferred a physically changed cue 9/48 times, including reversed shoulder motion. This experiment has no production authority.
- [Batch replay](../../exercise_libraries/consistency_20261227/batch.json) compares the original 73 records at the catalogue boundary with unchanged upstream decisions. Detection improved from 8 to 14 of 17 issues with five false alarms in both runs. Eleven uncertain labels stay outside the rates. [Four historical sets](../../exercise_libraries/consistency_20261227/historical/scores.json) retained 112/119 detected, 16 false alarms and 97 matched explanations.

## Local response caches

Keep generated response caches and process logs out of Git. The benchmark scripts, reports and frozen JSON inputs remain tracked. Some offline replays need the original model responses. From the repository root in a clone with the December 27 snapshot, restore missing responses without overwriting local work.

```bash
git archive 65a0442dd1d28ee58409c62ed51067b6876f9b31 -- \
  ':(glob)exercise_libraries/**/cache/*' \
  ':(glob)exercise_libraries/**/*-cache/*' | tar --extract --skip-old-files
```

This restores only the repository's historical response caches. Runs that used temporary inputs outside the repository still require those inputs.
