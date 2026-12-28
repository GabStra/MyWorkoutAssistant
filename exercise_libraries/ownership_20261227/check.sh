set -euo pipefail
x=$(dirname "$0")
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
n=exercise_libraries/relations_20261227
p=exercise_library_generator_pkg
export PYTHONPATH=$b:.
$py -m py_compile "$p"/{contact_evidence,execution,catalogue_review,movement_trace,support_checks,movement_signature,evidence_gaps}.py "$x"/{blind_check,replay}.py tests/test_{support_roles,signature_evidence,evidence_ownership}.py
bash exercise_libraries/semantic_20261227/tests.sh
$py -m pytest -q tests/test_{exercise_library_generator_e2e,exercise_library_review_regressions,inventory_cache,review_batch_simplification,focused_transitions,transitions,relation_review,structured_relations,linux_warm_worker_gpu_args,support_checks,support_roles,signature_evidence,evidence_ownership}.py
$py "$x/replay.py" --verify
$py "$b/score_four.py" "$x" --judgments "$x/judgments.json" | cmp - "$x/scores.json"
$py "$b/consistency.py" "$x/wording" final source a b repeat c d e f > "$x/wording-verify.log"
$py "$b/score_consistency.py" "$x/wording/final"
$py "$b/score_relations.py" "$n/blind_pairs.json" | cmp - "$x/pairs.json"
$py exercise_libraries/transitions_20261227/check_caller.py |tail -1
for k in blind unseen safety final-blind; do
    "$py" "$x/blind_check.py" "$k.json" | cmp - "$x/$k-results.json"
done
sha256sum -c "$x/frozen.sha256"
