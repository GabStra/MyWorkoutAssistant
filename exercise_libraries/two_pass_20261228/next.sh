set -eu
export PYTHONPATH=.
py=.venv-linux/bin/python
t=exercise_libraries/two_pass_20261228
while ! test -s "$t/one/stats.json";do sleep 1;done
sha256sum --quiet -c "$t/code.sha256"
"$py" "$t/prepare.py" one
"$py" -u "$t/run.py" two >"$t/two/run.log" 2>&1
