#!/usr/bin/env bash
# Read-only. No model calls, writes, credentials or automatic retries.
set -eu
cd "$(dirname "$0")/../.."
t=exercise_libraries/two_pass_20261228
case "${1:-}" in
  --prompt) cat "$t/PROMPT.md"; exit ;;
  ""|--status) ;;
  *) echo "Use --status or --prompt" >&2; exit 2 ;;
esac
echo "Checkout $(git rev-parse --short HEAD)  $(date -Is)"
if sha256sum --quiet -c "$t/code.sha256"; then echo 'Generator source hash check passed'; else echo 'WARNING source drift since launch'; fi
python3 - "$t" <<'PY'
from pathlib import Path
import json,sys,collections
root=Path(sys.argv[1]).resolve()
def read(p):
    if p.exists():
        try:return json.loads(p.read_bytes())
        except ValueError: print('File being written or invalid',p.name)
    return {}
live=[]
for path in Path('/proc').glob('[0-9]*/cmdline'):
    try: args=path.read_bytes().decode(errors='replace').split(chr(0))
    except OSError: continue
    for i,arg in enumerate(args):
        if arg.endswith(('/run.py','/next.sh')) and (path.parent/'cwd'/arg).resolve() in (root/'run.py',root/'next.sh'):
            live.append((path.parent.name,Path(arg).name,args[i+1] if i+1<len(args) else ''))
print('Active processes',live or 'none detected on this host')
if live:print('DO NOT relaunch. next.sh waits for pass one and starts two automatically when preparation succeeds.')
for group in ('one','two'):
    folder=root/group
    stats=read(folder/'stats.json')
    published=(folder/'library.json').exists()
    d=read(folder/('library.coverage.json' if published else 'checkpoint.coverage.json'))
    selection=read(folder/'selection.json')
    requests=folder/'requests.jsonl'
    calls=[]
    if requests.exists():
        for line in requests.read_bytes().splitlines():
            try:calls.append(json.loads(line))
            except ValueError:print('Partial request record')
    print('\nPass',group,'|', 'output exists' if published else 'ended without library' if stats else 'started, check PID' if calls else 'no completed calls')
    print('Selected',len(selection.get('selection',[])) if selection else 'pending','| completed HTTP calls',len(calls),'| elapsed seconds through last event',stats.get('seconds',max((r['end'] for r in calls),default=0)))
    if calls: print('Most frequent prompts',collections.Counter(x['prompt'] for x in calls).most_common(4))
    if d:print('Decisions',dict(collections.Counter(d.get('publicationDecisions',{}).values())),'|',str(d.get('error',''))[:260])
    if (folder/'run.log').exists():
        lines=(folder/'run.log').read_text(errors='replace').splitlines()
        for line in lines[-3:]:
            if any(k in line.lower() for k in ('request','batch','safety limit','retrying','waiting','complete','failed')) and not any(k in line.lower() for k in ('token','authorization','bearer','api_key')): print(line[:200])
print('\nAudit files',sorted(p.name for p in root.glob('*_audit.json')))
print('Read HANDOFF.md before continuing. Use --prompt for the new chat.')
PY
