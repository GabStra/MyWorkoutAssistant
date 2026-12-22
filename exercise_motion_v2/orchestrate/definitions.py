"""``definition`` command: list plan exercises, draft a contract for review, approve it explicitly.

  definition list    --plan P
  definition draft   --plan P --exercise NAME --out-dir D [--llama-url U]
  definition show    --review R
  definition approve --review R --confirm DIGEST
Drafting never approves. Approval quotes the digest ``show`` prints for the file as it stands.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..discovery import definition
from ..discovery.contract import critique
from ..discovery.llama_server import chat
from ..discovery.model import ClientError
from ..discovery.reply import extract_json
from .policy import EXIT_OK, EXIT_REJECTED, EXIT_USAGE

DRAFT_TIMEOUT_S = 240
DRAFT_ATTEMPTS = 2


class JsonModel:
    """llama-server chat completion constrained to JSON, optionally to one schema."""

    def __init__(self, base_url: str):
        self.url = base_url

    def ask(self, prompt: str, images=(), timeout_s: float = DRAFT_TIMEOUT_S, schema: dict | None = None) -> str:
        return chat(self.url, prompt, images, timeout_s, schema, "definition")


def draft_contract(exercise: dict, client: JsonModel) -> dict:
    """One validated proposal (bounded retries), then the existing contradiction critic."""
    error: Exception | None = None
    for _ in range(DRAFT_ATTEMPTS):
        try:
            rejected = f"\nYour previous reply was rejected: {error}" if error else ""
            reply = client.ask(definition.draft_prompt(exercise) + rejected, schema=definition.draft_schema(exercise))
            contract = definition.build_contract(exercise, extract_json(reply))
            break
        except (ClientError, definition.DefinitionError) as exc:
            error = exc
    else:
        raise definition.DefinitionError(f"no usable draft: {error}")
    patched, applied = critique(contract, client, DRAFT_TIMEOUT_S)
    if not applied:
        return contract
    nested = patched["motionContext"]["exerciseDefinition"]
    nested["completionMode"] = patched["completionMode"]
    patched["requiresReturnToStart"] = patched["completionMode"] == "return_to_start"
    patched["criticPatches"] = applied
    return contract if definition.consistency_problems(patched) else patched


def _write(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(document, indent=2), encoding="utf-8")
    tmp.replace(path)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _list(a) -> int:
    for row in definition.list_exercises(_read(a.plan)):
        gear = [e["name"] for e in [row["primaryEquipment"], *row["requiredAccessories"]] if e]
        print(f"{definition.slug(row['name'])}\t{row['id']}\t{', '.join(gear) or 'no equipment'}")
    return EXIT_OK


def _draft(a) -> int:
    exercise = definition.find_exercise(_read(a.plan), a.exercise)
    path = a.out_dir / f"{definition.slug(exercise['name'])}.review.json"
    if path.exists() and not a.replace:
        raise definition.DefinitionError(f"{path} exists (hand edits would be lost); pass --replace")
    _write(path, definition.review_document(exercise, draft_contract(exercise, JsonModel(a.llama_url))))
    print(path)
    return _describe(path)


def _describe(path: Path) -> int:
    review = _read(path)
    contract = review["contract"]
    for key in ("exerciseName", "definingAction", "completionMode", "bilateralExecution", "validStartState",
                "validEndState", "requiredPhases", "handRelationship", "barPosition"):
        print(f"{key}: {contract.get(key)}")
    print(f"accessory geometry: {review['accessoryKinds']}")
    for problem in definition.consistency_problems(contract):
        print(f"PROBLEM: {problem}")
    if not definition.consistency_problems(contract):
        for gap in definition.generation_gaps(contract, review["accessoryKinds"]):
            print(f"v2 cannot generate yet: {gap}")
    print(f"To approve after reading {path}:\n  definition approve --review '{path}' "
          f"--confirm {definition.review_digest(review)[:16]}")
    return EXIT_OK


def _approve(a) -> int:
    review = _read(a.review)
    contract = definition.approve(review, a.confirm, datetime.now(timezone.utc).isoformat())
    stem = a.review.name.removesuffix(".review.json")
    target = a.review.with_name(f"{stem}.contract.json")
    _write(target, contract)
    _write(a.review.with_name(f"{stem}.accessory-kinds.json"), review["accessoryKinds"])
    print(target)
    for gap in definition.generation_gaps(contract, review["accessoryKinds"]):
        print(f"v2 cannot generate yet: {gap}")
    for accessory, kind in review["accessoryKinds"].items():
        print(f"generate with --accessory-kind {accessory}={kind}")
    return EXIT_OK


def register_parser(subparsers) -> None:
    parser = subparsers.add_parser("definition", help="draft and explicitly approve exercise definitions")
    actions = parser.add_subparsers(dest="action", required=True)
    listing = actions.add_parser("list")
    listing.add_argument("--plan", type=Path, required=True)
    draft = actions.add_parser("draft")
    draft.add_argument("--plan", type=Path, required=True)
    draft.add_argument("--exercise", required=True, help="plan exercise id, name or slug")
    draft.add_argument("--out-dir", type=Path, required=True)
    draft.add_argument("--llama-url", default="http://127.0.0.1:8090")
    draft.add_argument("--replace", action="store_true")
    show = actions.add_parser("show")
    show.add_argument("--review", type=Path, required=True)
    approval = actions.add_parser("approve")
    approval.add_argument("--review", type=Path, required=True)
    approval.add_argument("--confirm", required=True, help="digest printed by draft or show")


def command(args: argparse.Namespace) -> int:
    handlers = {"list": _list, "draft": _draft, "show": lambda a: _describe(a.review), "approve": _approve}
    try:
        return handlers[args.action](args)
    except definition.DefinitionError as exc:
        print(f"definition rejected: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
