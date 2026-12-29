"""Measured --direct regeneration after effort-free & order-independent dedup fixes."""
from collections import Counter
import json
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch
import httpx

from exercise_library_generator_pkg import generator as g
from workout_generator_pkg.llm_config import resolve_llm_endpoint

root = Path(__file__).parent.resolve()
base = root.parent / "regen_20261229/base_176.json"
equipment_file = root.parent / "two_pass_20261228/equipment.json"

e = resolve_llm_endpoint()
print(f"Using model={e.model} provider={e.base_url}", flush=True)

sys.argv = [
    "exercise_library_generator.py",
    "--direct",
    "--base-library", str(base),
    "--equipment-file", str(equipment_file),
    "--skip-capabilities",
    "--output-file", str(root / "library.json"),
    "--max-workers", "7",
]

send = httpx.Client.send
lock = threading.Lock()
calls = Counter()
statuses = Counter()
start = time.monotonic()


def elapsed():
    return round(time.monotonic() - start, 3)


def measured(self, request, *args, **kwargs):
    if not request.url.path.endswith("/chat/completions"):
        return send(self, request, *args, **kwargs)
    data = json.loads(request.content)
    prompt = str(data["messages"][0]["content"])[:48]
    with lock:
        calls[prompt] += 1
        i = sum(calls.values())
    t = elapsed()
    status = "error"
    try:
        result = send(self, request, *args, **kwargs)
        status = result.status_code
        return result
    finally:
        with lock:
            statuses[str(status)] += 1
            with (root / "requests.jsonl").open("a") as f:
                print(json.dumps(dict(i=i, prompt=prompt, start=t, end=elapsed(), status=status)), file=f)


try:
    with patch.object(httpx.Client, "send", measured):
        g.main()
finally:
    (root / "stats.json").write_text(json.dumps(dict(
        seconds=elapsed(),
        requests=sum(calls.values()),
        prompts=dict(calls),
        statuses=dict(statuses),
        model=e.model,
        provider=e.base_url,
    ), indent=2) + "\n")
