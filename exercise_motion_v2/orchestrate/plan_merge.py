"""Per-exercise legacy fallback for a whole plan: which exercises v2 left over, and one merged package.

``pending`` prints the names legacy still has to do. ``merge`` attaches the accepted v2 movements to the
legacy package (or to the original plan when legacy wrote none); every other entry stays as legacy left it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import report
from .plan import _read, _write, attach_movements, selected_definitions


def accepted(definitions: list[dict], rows: dict) -> dict[str, dict]:
    """Definition id -> status row for the exercises whose v2 movement passed."""
    return {d["id"]: rows[d["id"]] for d in definitions
            if rows.get(d["id"], {}).get("status") == "completed" and rows[d["id"]].get("visualReview") == "passed"}


def movement_hashes(node, found: dict, is_definition=False) -> dict[str, set]:
    if isinstance(node, list):
        for item in node:
            movement_hashes(item, found, is_definition)
    elif isinstance(node, dict):
        key = node.get("id") if is_definition else node.get("exerciseDefinitionId")
        if key and node.get("movementRef"):
            found.setdefault(key, set()).add(node["movementRef"].get("contentHash"))
        for name, value in node.items():
            if name != "exerciseMovements":
                movement_hashes(value, found, name == "exerciseDefinitions")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="plan_merge")
    parser.add_argument("command", choices=("pending", "merge"))
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--report-dir", type=Path, help="rewrite the progress files to cover both engines")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--incremental-package", type=Path)
    parser.add_argument("--legacy-exit", type=int, default=0)
    a = parser.parse_args(argv)
    plan, rows = _read(a.plan), _read(a.status)
    definitions = selected_definitions(plan, a.only)
    done = accepted(definitions, rows)
    pending = [d for d in definitions if d["id"] not in done]
    if a.command == "pending":
        print("\n".join(d["name"] for d in pending))
        return 0
    before = movement_hashes(plan, {})
    base = _read(a.legacy) if a.legacy and a.legacy.is_file() else plan
    enriched, attached = attach_movements(base, done, True)
    _write(a.out, enriched)
    if a.incremental_package:
        a.incremental_package.parent.mkdir(parents=True, exist_ok=True)
        _write(a.incremental_package, enriched)
    if a.report_dir:
        report.combine(a.report_dir, a.run_id, definitions, rows, a.status.parent, set(done), a.legacy_exit)
    after = movement_hashes(enriched, {})
    missing = [d["name"] for d in pending if not after.get(d["id"], set()) - before.get(d["id"], set())]
    print(f"wrote {a.out}: {len(attached)} v2 movements, {len(pending) - len(missing)} legacy")
    if missing:
        print("no movement from either engine: " + ", ".join(missing), file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
