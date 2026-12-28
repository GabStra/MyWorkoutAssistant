set -euo pipefail
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
p=exercise_library_generator_pkg
v=$(dirname "$0")
n=exercise_libraries/relations_20261227
d=exercise_libraries/semantic_20261227
f=exercise_libraries/focused_20261227
export PYTHONPATH=$b:.
$py -m py_compile "$p"/{contact_constraints,execution,evidence_gaps,motion_evidence,movement_contract,phase_review,physical_evidence,physical_model}.py
bash "$d/tests.sh"
$py -m pytest -q tests/test_{exercise_library_generator_e2e,exercise_library_review_regressions,inventory_cache,review_batch_simplification,focused_transitions,transitions,relation_review,structured_relations,linux_warm_worker_gpu_args}.py
$py "$n/replay.py" --verify
$py "$b/score_four.py" "$n" --judgments "$d/judgments.json" > "$v/scores.json"
cmp "$v/scores.json" "$n/scores.json"
$py "$b/consistency.py" "$n" final source a b repeat c d e f > "$v/wording.log"
$py "$b/score_consistency.py" "$n/final"
$py "$b/score_relations.py" "$n/blind_pairs.json" | cmp - "$n/final/pairs.json"
$py "$b/score_transitions.py" > "$v/transitions.log"
$py "$b/focused_benchmark.py" > "$v/focused.log"
$py "$f/verify.py"
sha256sum -c "$v/before.sha256" > "$v/checks.log"
wc -l "$v/checks.log"
