set -euo pipefail
x=$(dirname "$0")
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
n=exercise_libraries/relations_20261227
p=exercise_library_generator_pkg
export PYTHONPATH=$b:.
$py -m py_compile "$p"/{movement_contract,structured_relations,relation_review,catalogue_review,movement_signature,motion_evidence}.py "$x"/{funnel,replay,generation}.py tests/test_{support_roles,signature_evidence,evidence_ownership,relationship_veto,event_comparison,phase_signatures,reference_frames,working_events,property_change,catalogue_linkage}.py
bash exercise_libraries/semantic_20261227/tests.sh
$py -m pytest -q tests/test_{exercise_library_generator_e2e,exercise_library_review_regressions,inventory_cache,review_batch_simplification,focused_transitions,transitions,relation_review,structured_relations,linux_warm_worker_gpu_args,support_checks,support_roles,signature_evidence,evidence_ownership,relationship_veto,event_comparison,phase_signatures,reference_frames,working_events,property_change,catalogue_linkage}.py
$py -m py_compile "$b/score_pipeline.py"
$py "$x/generation.py" > "$x/generation-verify.log"
$py "$x/replay.py" --previous --verify
$py "$x/funnel.py" > "$x/final.log"
$py "$b/score_four.py" "$x" --judgments "$x/current-judgments.json" | cmp - "$x/scores.json"
$py "$b/score_pipeline.py" exercise_libraries/states_20261227 "$x" | cmp - "$x/pipeline.json"
$py exercise_libraries/transitions_20261227/check_caller.py |tail -1
sha256sum -c "$x/frozen.sha256"
