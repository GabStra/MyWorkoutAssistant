# Workout generator: design fixes

Written 2026-12-30 after investigating 348 failing generator tests. Each section names the
shared flaw, the bugs it produced and the intended fix. Order of work is top to bottom.

## 1. Tests drift unnoticed (in progress)

Nothing ran the suite automatically, tests built equipment and requirements by hand instead of
going through the production loader, and fake model replies were written per file in old formats.

- Update or delete tests for behaviour that was deliberately changed.
- Build shared test data through `_load_exercise_library_payload`.
- Run the suite on every push (`.github/workflows/workout-generator-tests.yml`).
- A test that exposes an open bug below is marked `xfail(strict=True)` with the section number,
  so it fails loudly once the bug is fixed.

## 2. Unstated or impossible wishes pass silently

A goal with no applicable options is skipped without notice; with no goals any valid plan wins.
Bugs: a time repair adds a set; a role goal over weekly roles does nothing; calf work drops from
5 sets to 3 (below its preferred minimum) without asking.

Fix: the solver always ends with "stay closest to the current plan", reports the goals it skipped,
and asks before trading preferred volume. This replaces the repair-only `preserve_candidate` patch.
`preserve_candidate` today does not cover drafting or the relocation path in `allocation.py`.

## 3. No single definition of a goal or error code

Names are repeated as literals (`workload_economy`: 51 occurrences in 11 files).
Bugs: `demand_distribution` can crash (`StopIteration`, its cost entry is missing); the audit emits
`session_time_exceeded` but two guards in `planning_tools.py` still match `duration_exceeded`;
retired duration goals break saved conversations.

Fix: one registry per concept (name, label, cost builder, availability, retirement) from which
schemas, labels and error-code sets are derived; a missing entry fails at import.

## 4. Explicit user choices are not protected

`canonical_execution_order_draft` is called from several paths with no record of what the user set.
Bug: a requested exercise swap is silently sorted back.

Fix: record user-set order in the draft; normalisers leave it alone and report conflicts.

## 5. Two layers disagree on what is valid

`_check_decision_finding` rewrites a reviewer `clarify` into a `repair` without an edit owner, which
the parser rejects, so the whole review fails. A finding without `disposition` raises `KeyError`.

An assessed redistribution repair offers only `useSolverMenu`, but compiling that choice demands
`redistributionTargets`, which the tool does not accept, so it cannot succeed.

Fix: convert only into valid states, and let one bad finding be corrected on its own.

## Smaller open items

- Search time is reserved for an ordering polish that is skipped when `ordering_` goals are tiered.
- Demand-union and combined-region target wording was removed from the audit guidance; confirm intent.
- The final review no longer has to assess each source requirement; confirm intent.
- A saved alternative plan has no code-computed options, so its repair can only decline. Computing
  them is the fix; letting the model type edits instead is ruled out by the repair tests.
- A model that keeps calling a withheld search is never paused: `interactive_shell.py` checks
  `discovery_complete`, but the code now emits `lookup_no_progress`.
- The retained-baseline message in `conflict_resolution.py` starts in lowercase.
- A redistribution covering every occurrence with no code menu can only decline; confirm whether the shell can supply a menu.
- `allocation._milp_solve` checks re-solved continuous values but returns the old unchecked `counts` as optimal; refresh them after `canonical = projected`.
