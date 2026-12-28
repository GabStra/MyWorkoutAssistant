set -euo pipefail
x=$(dirname "$0")
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
n=exercise_libraries/relations_20261227
p=exercise_library_generator_pkg
export PYTHONPATH=$b:.
$py -m py_compile "$p"/{movement_contract,structured_relations,relation_review,catalogue_review,movement_signature,motion_evidence}.py "$x"/{pairs,replay}.py tests/test_{support_roles,signature_evidence,evidence_ownership,relationship_veto,event_comparison,phase_signatures,reference_frames,working_events,property_change}.py
bash exercise_libraries/semantic_20261227/tests.sh
$py -m pytest -q tests/test_{exercise_library_generator_e2e,exercise_library_review_regressions,inventory_cache,review_batch_simplification,focused_transitions,transitions,relation_review,structured_relations,linux_warm_worker_gpu_args,support_checks,support_roles,signature_evidence,evidence_ownership,relationship_veto,event_comparison,phase_signatures,reference_frames,working_events,property_change}.py
$py "$x/replay.py" --verify
$py "$b/score_four.py" "$x" --judgments "$x/judgments.json" | cmp - "$x/scores.json"
$py "$b/consistency.py" "$x/wording" final source a b repeat c d e f > "$x/wording-verify.log"
$py "$b/score_consistency.py" "$x/wording/final"
cmp "$x/wording/final/scores.json" exercise_libraries/spatial_20261227/wording/final/scores.json
$py "$x/pairs.py" historical prior blind unseen new heldout confirmation freshset validation working properties spatial states --verify
$py "$x/pairs.py" --previous historical prior blind unseen new heldout confirmation freshset validation working properties spatial states --verify
$py "$x/pairs.py" --reader historical prior blind unseen new heldout confirmation freshset validation working properties spatial --verify
$py exercise_libraries/transitions_20261227/check_caller.py |tail -1
sha256sum -c "$x/frozen.sha256"
$py "$x/summary.py" | cmp - "$x/summary.json"
for set in historical prior blind unseen new heldout confirmation freshset validation working properties spatial; do
    cmp "$x/previous-$set-results.json" "exercise_libraries/spatial_20261227/$set-results.json"
done
for cohort in previous fresh holdout live scores; do
    cmp "$x/$cohort.json" "exercise_libraries/spatial_20261227/$cohort.json"
done
$py "$x/coverage.py" | cmp - "$x/coverage.log"
$py "$x/funnel.py" > "$x/funnel.log"
$py "$x/coverage.py" --previous | cmp - "$x/previous-coverage.log"
$py -m py_compile "$x"/{coverage,funnel,summary,stages,diagnose}.py
