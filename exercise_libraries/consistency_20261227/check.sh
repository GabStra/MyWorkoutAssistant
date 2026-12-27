set -eu
py=.venv-linux/bin/python
b=benchmarks/exercise_generalization
export PYTHONPATH=$b:.
o=$(dirname "$0")
$py $b/consistency.py "$o" "$1" source a b repeat >"$o/$1.log"
$py $b/score_consistency.py "$o/$1"
$py "$o/historical/replay.py" >"$o/historical/log"
$py $b/score_four.py "$o/historical" --pending >"$o/historical/pending.json"
