"""Measured --structured-discovery regeneration on top of the clean 176-exercise base."""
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
two_pass = root.parent / "two_pass_20261228"
equipment_file = two_pass / "equipment.json"

# Build clean 176-exercise base by dropping the 3 weak exercises now disallowed by constraint_space.py.
DROP_NAMES = {
    "Hanging Hamstring Hold",
    "Incline Bench Dumbbell Shrug",
    "Single-Leg Two-Handed Dumbbell Calf Raise",
}
src_lib = json.loads((two_pass / "one/library.json").read_text())
src_cov = json.loads((two_pass / "one/library.coverage.json").read_text())
dropped_ids = {r["id"] for r in src_lib["exerciseDefinitions"] if r["name"] in DROP_NAMES}
clean_lib = dict(
    src_lib,
    exerciseDefinitions=[r for r in src_lib["exerciseDefinitions"] if r["id"] not in dropped_ids],
)
assert len(clean_lib["exerciseDefinitions"]) == 176, len(clean_lib["exerciseDefinitions"])
base_path = root / "base_176.json"
base_cov_path = root / "base_176.coverage.json"
base_path.write_text(json.dumps(clean_lib, ensure_ascii=False, indent=2) + "\n")
base_cov_path.write_text(json.dumps(src_cov, ensure_ascii=False, indent=2) + "\n")

e = resolve_llm_endpoint()
assert (e.base_url, e.model) == ("https://opencode.ai/zen/go/v1", "deepseek-v4.1-flash")

sys.argv = [
    "exercise_library_generator.py",
    "--base-library", str(base_path),
    "--equipment-file", str(equipment_file),
    "--skip-capabilities",
    "--structured-discovery",
    "--output-file", str(root / "library.json"),
    "--review-checkpoint-file", str(root / "checkpoint.json"),
    "--inventory-cache-dir", str(root / "cache"),
    "--max-workers", "7",
    "--audit-passes", "1",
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
        if i % 50 == 0:
            print("Requests", i, "seconds", elapsed(), flush=True)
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
