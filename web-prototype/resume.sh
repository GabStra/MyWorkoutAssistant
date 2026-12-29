#!/usr/bin/env bash
# Rebuild the website and serve it. See docs/web_prototype_handoff.md.
#   ./web-prototype/resume.sh          build, then serve on http://localhost:8000
#   ./web-prototype/resume.sh test     build, then run the checks (needs WORKOUT_BACKUP)
set -euo pipefail
cd "$(dirname "$0")/.."
sh ./gradlew -p web-prototype site
if [ "${1:-}" = test ]; then
  : "${WORKOUT_BACKUP:?Set WORKOUT_BACKUP to a backup file exported from the phone app}"
  failed=0
  for name in screens spacing engine; do
    log="web-prototype/build/$name.log"
    node "web-prototype/tests/$name.mjs" >"$log" 2>&1 || failed=1
    if grep -E '^FAIL|page errors: \[' "$log"; then failed=1; fi
    echo "$name: $(grep -cE '^ok' "$log") passed (log: $log)"
  done
  exit $failed
fi
echo "Serving http://localhost:8000 (Ctrl+C to stop)."
echo "Phone or watch over adb: adb -s <device> reverse tcp:8000 tcp:8000"
exec python3 -m http.server 8000 --bind 127.0.0.1 -d web-prototype/site
