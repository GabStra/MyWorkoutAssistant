set -eu
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
export PYTHONPATH=$b:. OMP_NUM_THREADS=4
$py -m pytest -q tests/test_{semantic_neighbors,wording_consistency,movement_signature,movement_keys,phase_review,physical_evidence,evidence_gaps,evidence_recovery,catalogue_review,score_four,execution,mechanics,contact_constraints,physical_model,reconciliation,movement_trace,movement_contract,exercise_generalization,workout_generator_semantic_retrieval}.py
