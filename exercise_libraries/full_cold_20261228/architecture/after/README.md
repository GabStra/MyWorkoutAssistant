# Additive generation benchmark

The [replay](../benchmark.py) checked the original [frozen inputs](../frozen.json) and [145 reference IDs](../candidate_ids.json). It used the existing independently reviewed aliases. Only the hash-checked archived fixtures were given new revision data for testing. Production import requires a matching review revision for instructions.

## Coverage and quality

The [reference library](reference.json) loaded with the same 145 IDs in order, preserving 108 prior entries and adding 37. Repeating the merge without passing aliases again preserved the rows. A [seven-scope replay](repeat.json) supplied those same 145 proposals to the production selection path. All 145 matched, none needed generation and the test forbade model calls. Discovery itself was simulated.

Using previously accepted entries as the base and **all** fresh publications as input yielded 159 entries, including 145 acceptable, 10 uncertain and four problematic descriptions. These are unchanged from the earlier controlled comparison. The reference set uses the quality labels for selection. It measures retention and cannot estimate quality on new generations. An unfiltered merge still needs the seven reviewed aliases to avoid the known duplicate pairs.

## Changes and recovery

| Check | Result |
|---|---|
| Setup and execution changed independently | Both update and import rejected all 290 stale revisions |
| Removing one gear item at a time | All 12 exclusions matched linked IDs on both libraries |
| Renaming one item at a time | All 12 renames preserved all rows on both libraries |
| Removing one capability at a time | Update and import agreed on all 17 changes per library |
| Restoring the original inventory | All original active IDs and full rows recovered |
| Removing the rope on the reference set | Eight excluded, 15 of 23 cable exercises retained |

All eight excluded reference setups explicitly use the rope. For other capability changes, agreement between the two consumers is a consistency check. It does not independently establish that every requirement is minimal. The old loader accepted the 94 edited setups and the old import merged missing hardware back in.

[Reference equipment results](reference_equipment.json) · [94-row controls and cue mutations](changes.json) · [Merge counts and timings](reuse.json) · [Frozen gate replay](gates.json)

The local CLI timing measures three unfiltered offline merges including process startup. This test made no paid requests. It does not measure live discovery, pricing, or performance on new equipment. No app library was installed.
