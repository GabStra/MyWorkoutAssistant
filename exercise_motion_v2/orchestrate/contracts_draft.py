"""Draft and approve the definition of every plan exercise that was given no contract. No user input.

A ``movementDefinition`` on the plan exercise (the reply ``definition.draft_schema`` asks for, written by the
exercise generator) is used in place of the model draft, under the same validation, critic and approval; an
invalid one is reported and drafted instead. An approved exercise definition the plan carries wins over both. Results are kept in
``<out-dir>/definitions`` under a digest of what they were drafted from, so a resumed run reuses them and a
changed plan is drafted again.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from ..contracts import digest
from ..discovery import definition
from ..discovery.llama_server import PARALLEL, serving
from ..discovery.model import ClientError
from .definitions import JsonModel, critiqued, draft_contract

# Fields of an approved plan definition that a draft may not replace.
PLAN_FIELDS = ("definingAction", "completionMode", "variantQualifiers", "bilateralExecution", "barPosition",
               "contacts", "motionView", "cableFrom", "cableHeight", "cableHandle", "grip",
               "bodyLine")


def with_plan_definition(contract: dict, planned: dict) -> dict:
    """``contract`` saying what the plan's own definition says, wherever it says something."""
    kept = {key: planned[key] for key in PLAN_FIELDS if planned.get(key) is not None}
    if not kept:
        return contract
    contract = json.loads(json.dumps(contract))
    contract["motionContext"]["exerciseDefinition"].update(kept)
    for key in ("definingAction", "completionMode", "bilateralExecution", "barPosition"):
        if key in kept:
            contract[key] = kept[key]
    if "bilateralExecution" in kept:  # the video may not correct what the plan states (movement.check_posture)
        contract["executionGiven"] = True
    if "definingAction" in kept:  # nor the plan's own sentence
        contract["actionGiven"] = True
    contract["requiresReturnToStart"] = contract["completionMode"] == "return_to_start"
    observable = contract["observableMotionSpec"]
    observable["requiresReturnToStart"] = contract["requiresReturnToStart"]
    observable["mustShowFullCycle"] = contract["completionMode"] != "stable_hold"
    return contract


def draft_missing(plan: dict, definitions: list[dict], contracts: dict, a: argparse.Namespace) -> dict[str, str]:
    """Add the missing contracts to ``contracts`` (name -> bytes, contract); return id -> why one is absent."""
    errors: dict[str, str] = {}

    def draft(item: dict) -> None:
        try:
            contract = _contract(plan, item, a)
        except (definition.DefinitionError, ClientError, KeyError, ValueError) as exc:
            errors[item["id"]] = f"no definition could be drafted: {exc}"
            return
        contracts[item["name"]] = (json.dumps(contract, sort_keys=True).encode(), contract)

    missing = [item for item in definitions if item["name"] not in contracts]
    with ThreadPoolExecutor(PARALLEL) as pool:  # as many as the server answers at once
        list(pool.map(draft, missing))
    return errors


def _contract(plan: dict, item: dict, a: argparse.Namespace) -> dict:
    exercise = definition.list_exercises({**plan, "exerciseDefinitions": [item]})[0]
    planned = (item.get("motionContext") or {}).get("exerciseDefinition") or {}
    given = item.get("movementDefinition")
    stem = f"{definition.slug(item['name'])}-{digest([exercise, planned, given])[:12]}"
    path = a.out_dir / "definitions" / f"{stem}.contract.json"
    if path.is_file():
        cached = json.loads(path.read_text(encoding="utf-8"))
        # contracts cached before the mark existed; the file name pins the plan's definition
        marks = {"executionGiven": "bilateralExecution", "actionGiven": "definingAction"}
        return {**cached, **{mark: True for mark, key in marks.items() if key in planned}}
    proposed = None
    if given is not None:
        try:
            proposed = definition.build_contract(exercise, given)
        except definition.DefinitionError as exc:
            print(f"{item['name']}: movementDefinition rejected, drafting instead: {exc}", flush=True)
    with serving(a.llama_url):
        client = JsonModel(a.llama_url)
        if proposed is None:
            print(f"{item['name']}: drafting its definition", flush=True)
            draft = draft_contract(exercise, client)
        else:
            draft = critiqued(proposed, client)
    draft = with_plan_definition(draft, planned)
    if given is not None and proposed is not None:  # the generator stated it, not this drafter
        draft["actionGiven"] = True
    review = definition.review_document(exercise, draft)
    contract = definition.approve(review, definition.review_digest(review), datetime.now(timezone.utc).isoformat())
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(contract, indent=2), encoding="utf-8")
    temporary.replace(path)
    return contract
