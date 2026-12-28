"""Head-to-head benchmark of direct_pipeline.audit_entries on all 183 blind-audited candidates.

Runs ONLY Stage 3a Direct Blind Audit (~23 batched calls, ~15 seconds, zero generation)
against the exact 183 frozen candidates from previous (73), one (68), and two (42),
comparing precision, recall, and repair-routing accuracy against the legacy 990-call gate.
"""
import json
from pathlib import Path
import time
import httpx
from openai import OpenAI

from exercise_library_generator_pkg.direct_pipeline import audit_entries
from workout_generator_pkg.llm_config import llm_session_headers, require_api_key, resolve_llm_endpoint

ROOT = Path(__file__).resolve().parents[2]
TWO_PASS = ROOT / "exercise_libraries" / "two_pass_20261228"
OUT = Path(__file__).parent / "direct_audit_benchmark_183.json"


def _usable_quality(r: dict) -> bool:
    return r["verdict"] == "ok" and not r["target"]


def _strict_usable(r: dict) -> bool:
    return _usable_quality(r) and r["novelty"]["verdict"] == "distinct"


def main():
    gear = json.loads((TWO_PASS / "equipment.json").read_text())
    cohorts = {
        "previous": json.loads((TWO_PASS / "previous_audit.json").read_text()),
        "one": json.loads((TWO_PASS / "one_audit.json").read_text()),
        "two": json.loads((TWO_PASS / "two_audit.json").read_text()),
    }

    # Build normalized audit entries with unique cohort-prefixed IDs.
    entries = []
    meta = {}
    for cname, rows in cohorts.items():
        for r in rows:
            uid = f"{cname}:{r['n']}"
            entries.append({
                "id": uid,
                "name": r["name"],
                "equipment": r["equipment"],
                "tracking": r["tracking"],
                "setupCue": r["setup"],
                "executionCue": r["execution"],
                "primaryMuscles": r["primary"],
            })
            meta[uid] = (cname, r)

    endpoint = resolve_llm_endpoint()
    api_key = require_api_key(endpoint)
    call_count = 0

    def counted_send(self, request, *args, **kwargs):
        nonlocal call_count
        if request.url.path.endswith("/chat/completions"):
            call_count += 1
        return orig_send(self, request, *args, **kwargs)

    orig_send = httpx.Client.send
    t0 = time.monotonic()
    with httpx.Client(timeout=httpx.Timeout(120.0)) as http_client:
        httpx.Client.send = counted_send
        try:
            client = OpenAI(
                api_key=api_key,
                base_url=endpoint.base_url,
                default_headers=llm_session_headers(endpoint),
                http_client=http_client,
            )
            results = audit_entries(entries, gear, client, batch_size=6, max_workers=7, reasoning_effort=None)
        finally:
            httpx.Client.send = orig_send
    elapsed = round(time.monotonic() - t0, 2)

    OUT.write_text(json.dumps({
        "model": endpoint.model,
        "provider": endpoint.base_url,
        "calls": call_count,
        "seconds": elapsed,
        "results": results,
    }, indent=2) + "\n")

    print(f"Direct Blind Audit completed: {call_count} HTTP calls in {elapsed}s for {len(entries)} exercises ({endpoint.model})\n")
    tot = dict(n=0, p=0, p_qok=0, p_strict=0, qok_all=0, strict_all=0, repair=0, reject=0)
    for cname, rows in cohorts.items():
        p = [r for r in rows if results[f"{cname}:{r['n']}"]["verdict"] == "pass"]
        rep = [r for r in rows if results[f"{cname}:{r['n']}"]["verdict"] == "repair"]
        rej = [r for r in rows if results[f"{cname}:{r['n']}"]["verdict"] == "reject"]
        p_qok = sum(_usable_quality(r) for r in p)
        p_strict = sum(_strict_usable(r) for r in p)
        qok_all = sum(_usable_quality(r) for r in rows)
        strict_all = sum(_strict_usable(r) for r in rows)
        tot["n"] += len(rows)
        tot["p"] += len(p)
        tot["p_qok"] += p_qok
        tot["p_strict"] += p_strict
        tot["qok_all"] += qok_all
        tot["strict_all"] += strict_all
        tot["repair"] += len(rep)
        tot["reject"] += len(rej)
        print(
            f"{cname:8s} | PASS {len(p):2d}/{len(rows)} ({100*len(p)/len(rows):4.1f}%) "
            f"| QualityOK {p_qok:2d}/{len(p):2d} ({100*p_qok/len(p) if p else 0:5.1f}% prec, {100*p_qok/qok_all:5.1f}% rec) "
            f"| StrictUsable {p_strict:2d}/{len(p):2d} ({100*p_strict/strict_all:5.1f}% rec) "
            f"| repair={len(rep):2d} reject={len(rej):2d}"
        )
    print(
        f"{'TOTAL':8s} | PASS {tot['p']:2d}/{tot['n']} ({100*tot['p']/tot['n']:4.1f}%) "
        f"| QualityOK {tot['p_qok']:2d}/{tot['p']:2d} ({100*tot['p_qok']/tot['p']:5.1f}% prec, {100*tot['p_qok']/tot['qok_all']:5.1f}% rec) "
        f"| StrictUsable {tot['p_strict']:2d}/{tot['p']:2d} ({100*tot['p_strict']/tot['strict_all']:5.1f}% rec) "
        f"| repair={tot['repair']:2d} reject={tot['reject']:2d}"
    )


if __name__ == "__main__":
    main()
