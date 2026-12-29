"""``definition`` command: list plan exercises and draft their approved contracts.

  definition list    --plan P
  definition draft   --plan P --exercise NAME --out-dir D [--llama-url U]
  definition show    --review R
No step needs a person: drafting records the approval itself, bound to the digest of the review document it
writes beside the contract. What the person in the video moves is not asked here but measured when generating.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .. import resources
from ..discovery import definition
from ..discovery.contract import critique
from ..discovery.llama_server import chat, default_url, serving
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
            choices = extract_json(reply)
            if setup := definition.cable_setup(exercise):  # its height only: the other two read better in the draft
                height = extract_json(client.ask(setup[0], schema=setup[1])).get("cableHeight")
                choices = {**choices, "cableHeight": height}
            contract = definition.build_contract(exercise, choices)
            break
        except (ClientError, definition.DefinitionError) as exc:
            error = exc
    else:
        raise definition.DefinitionError(f"no usable draft: {error}")
    # nobody stated this start and end posture, so the video may correct it (movement.check_posture)
    return {**critiqued(contract, client), "poseDrafted": True}


def critiqued(contract: dict, client: JsonModel) -> dict:
    """``contract`` with the contradiction critic's patches, unless they would make it inconsistent."""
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
    # nothing else of this command uses a card, so the model gets the fast one where it fits
    with serving(a.llama_url, card=0 if (resources.free_mib(0) or 0) >= resources.LLAMA_MIB else None):
        review = definition.review_document(exercise, draft_contract(exercise, JsonModel(a.llama_url)))
    _write(path, review)
    print(path)
    _describe(path)
    return _approve(path, review)


def _describe(path: Path) -> int:
    review = _read(path)
    contract = review["contract"]
    for key in ("exerciseName", "definingAction", "completionMode", "bilateralExecution", "validStartState",
                "validEndState", "requiredPhases", "handRelationship", "barPosition"):
        print(f"{key}: {contract.get(key)}")
    print(f"accessory geometry: {review['accessoryKinds']}")
    for problem in definition.consistency_problems(contract):
        print(f"PROBLEM: {problem}")
    return EXIT_OK


def _approve(path: Path, review: dict) -> int:
    contract = definition.approve(review, definition.review_digest(review), datetime.now(timezone.utc).isoformat())
    stem = path.name.removesuffix(".review.json")
    target = path.with_name(f"{stem}.contract.json")
    _write(target, contract)
    _write(path.with_name(f"{stem}.accessory-kinds.json"), review["accessoryKinds"])
    print(target)
    for gap in definition.generation_gaps(contract, review["accessoryKinds"]):
        print(f"v2 cannot generate yet: {gap}")
    for accessory, kind in review["accessoryKinds"].items():
        print(f"generate with --accessory-kind {accessory}={kind}")
    return EXIT_OK


def register_parser(subparsers) -> None:
    parser = subparsers.add_parser("definition", help="draft approved exercise definitions")
    actions = parser.add_subparsers(dest="action", required=True)
    listing = actions.add_parser("list")
    listing.add_argument("--plan", type=Path, required=True)
    draft = actions.add_parser("draft")
    draft.add_argument("--plan", type=Path, required=True)
    draft.add_argument("--exercise", required=True, help="plan exercise id, name or slug")
    draft.add_argument("--out-dir", type=Path, required=True)
    draft.add_argument("--llama-url", default=default_url())
    draft.add_argument("--replace", action="store_true")
    show = actions.add_parser("show")
    show.add_argument("--review", type=Path, required=True)


def command(args: argparse.Namespace) -> int:
    handlers = {"list": _list, "draft": _draft, "show": lambda a: _describe(a.review)}
    try:
        return handlers[args.action](args)
    except definition.DefinitionError as exc:
        print(f"definition rejected: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"usage/config error: {exc}", file=sys.stderr)
        return EXIT_USAGE
