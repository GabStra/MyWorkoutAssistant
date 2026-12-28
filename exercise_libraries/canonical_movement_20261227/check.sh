set -eu
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
t=exercise_libraries/canonical_movement_20261227
export PYTHONPATH=$b:.
$py -m py_compile exercise_library_generator_pkg/{generator,discovery,movement_keys,catalogue_review,semantic_neighbors}.py "$t"/{inventory,replay,freeze,embeddings}.py "$t"/{live,revised}/run.py tests/test_canonical_movement.py
$py -m pytest -q tests/test_{canonical_movement,load_ownership,support_roles,evidence_ownership,catalogue_linkage,signature_evidence,physical_evidence,evidence_gaps,support_checks,catalogue_review,contact_constraints,evidence_recovery,execution,exercise_library_review_regressions,exercise_library_generator_e2e,catalogue_discovery}.py > "$t/test.log"
$py "$t/inventory.py" --offline > "$t/inventory-verify.log"
$py "$t/replay.py" --verify > "$t/offline.log"
$py "$t/revised/run.py" --offline > "$t/revised/verify.log"
$py "$t/live/run.py" --baseline --offline > "$t/live/verify.log"
$py "$b/score_four.py" "$t" --judgments exercise_libraries/linkage_20261227/current-judgments.json | cmp - "$t/scores.json"
echo verified
$py "$t/results.py"
