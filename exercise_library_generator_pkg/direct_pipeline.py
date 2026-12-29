"""3-stage direct-structured exercise library generator (~25-35 LLM calls total).

Stage 1: Coherent schema-enforced generation per equipment scope (~7 calls).
Stage 2: Deterministic equipment, schema, and setup validation + embedding shortlist (0 calls).
Stage 3: Batched blind quality audit + 1-shot targeted repair + batched duplicate check (~15-25 calls).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from typing import Any, Callable

from workout_generator_pkg.api_client import call_model
from workout_generator_pkg.library_profiles import CHOICES, FIELDS, VERSION, muscle_participation, validate_profile

from . import generator as g
from . import movement_contract, physical_requirements, semantic_neighbors
from .discovery import selection_key
from .incremental import Update
from .movement_keys import physical_setup
from .planning_profiles import _reconcile, _resource_facts, bind_requirements, binding

AUDIT_PROMPT = """You are an independent, blind reviewer of exercise definitions.
Evaluate each exercise strictly from its name, listed equipment, available capabilities, tracking type, setupCue, executionCue, and primaryMuscles.

Verdicts:
- "pass": Instructions are complete enough to execute unambiguously (conventional gym details are allowed), physically plausible, practical on the listed equipment/capabilities, consistent with the title, and primaryMuscles are biomechanically accurate. Both calf tags (FRONT_CALVES/BACK_CALVES) mean calves; tibialis is separate.
- "repair": The exercise is a valid, practical movement on this equipment, but has a specific fixable gap in setupCue/executionCue (e.g. material ambiguity in start position, grip/load placement, bench angle, kneeling/stance posture, or return path) OR a clearly implausible primary muscle label.
- "reject": Physically impossible, impractical/unsafe on the listed equipment or capabilities (e.g. bar/plate clearance blocked by bench or thighs, requiring two hands on a single-handle cable without a shared attachment, requiring an unlisted rack/restraint/wall/machine, or an unloaded movement with negligible target resistance), or fundamentally incoherent.

Be strict on real practicality/clearance issues and material cue ambiguities; do not nitpick conventional gym phrasing.
Return every supplied id exactly once with verdict and a concise reason (empty string for "pass")."""

REPAIR_PROMPT = """Repair ONLY the flagged issue(s) for each exercise definition while preserving the exact exercise identity, equipment, and tracking type.
Fix missing start position, grip/load placement, posture, clearance, or return details concisely in setupCue/executionCue, or fix clearly wrong primary/secondary muscle tags using only allowedMuscleGroups.
Formatting rules for setupCue and executionCue: single line, strictly under 150 characters, NO digits/numbers (never write 45, 90, 1, 2), and NO programming words (reps, sets, seconds, tempo, RPE, load/weight numbers).
Never add unlisted equipment or change the core movement. Return every supplied id exactly once."""

DEDUP_PROMPT = """Compare each pair of exercises (candidate vs peer) strictly by their physical movement and setup.
Preserve meaningful differences in primary equipment, load configuration (e.g. single dumbbell vs pair), body support (e.g. standing vs seated vs incline bench), movement path, grip orientation, and laterality (unilateral vs bilateral).
Do NOT treat effort, intensity, pace, zone, cadence, resistance level, tempo, recovery/sprint/interval/threshold/steady-state/endurance framing, or timer direction (COUNTUP vs COUNTDOWN) as distinct exercises — those belong in the workout prescription, not the exercise library.
Verdicts:
- "duplicate": Effectively the same movement and setup (alias, wording difference, or effort/intensity/protocol variant).
- "uncertain": Borderline overlap where the distinction is ambiguous.
- "distinct": Meaningfully different physical movement or setup.
Return every supplied pair id exactly once."""

GENERATE_PROMPT = """Generate novel, conventional, gym-practical exercise definitions for the supplied equipment scope.
Requirements:
- Propose ONLY genuinely distinct, practical exercises that are NOT already covered by existingExercises.
- Do NOT differentiate exercises by effort, intensity, pace, zone, cadence, resistance level, tempo, or protocol (e.g. no separate recovery, sprint, interval, tempo, threshold, steady-state, endurance, or high-cadence versions of the same movement) — effort belongs in workout programming, not the library.
- Every exercise must be safely executable using ONLY the scope's primary equipment (if any) and optional listed accessories, respecting their declared capabilities.
- Do NOT invent awkward, impractical, or clearance-blocked setups (e.g. barbell shrugs seated on an incline bench, barbell squats with bar held in front of thighs, unloaded hanging knee-flexion holds, or two-hand holds on a single cable handle).
- Write clear, complete setupCue and executionCue specifying start posture, grip/load placement, active movement path, and controlled return.
- STRICT formatting for setupCue, executionCue, jointAction, commonMistake, and family: single line, strictly under 150 characters each, NO digits or numbers (never write 30, 45, 90, 1, 2 — use qualitative words like "slight incline" or "right angle"), and NO programming terms (reps, sets, seconds, tempo, RPE, rest).
- Assign accurate primary muscleGroups (directly trained targets) and secondaryMuscleGroups (material assistants, disjoint from primary; exclude incidental posture stabilizers).
- Populate all planning fields using strictly the allowed vocabulary."""


def _json_call(
    client: Any,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    *,
    caller: Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]] | None = None,
    max_tokens: int = 8192,
    reasoning_effort: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    if caller is not None:
        return caller(messages, schema)
    content, _, _ = call_model(
        client,
        messages,
        model=model,
        output_schema=schema,
        reasoning_effort=reasoning_effort,
        max_tokens=max_tokens,
    )
    return json.loads(content)


def _audit_schema() -> dict[str, Any]:
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "verdict", "reason"],
        "properties": {
            "id": {"type": "string"},
            "verdict": {"type": "string", "enum": ["pass", "repair", "reject"]},
            "reason": {"type": "string"},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["reviews"],
        "properties": {"reviews": {"type": "array", "items": item}},
    }


def _repair_schema() -> dict[str, Any]:
    muscles = {"type": "array", "items": {"type": "string", "enum": sorted(g.MUSCLE_GROUPS)}}
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "setupCue", "executionCue", "muscleGroups", "secondaryMuscleGroups"],
        "properties": {
            "id": {"type": "string"},
            "setupCue": {"type": "string"},
            "executionCue": {"type": "string"},
            "muscleGroups": muscles,
            "secondaryMuscleGroups": muscles,
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["repairs"],
        "properties": {"repairs": {"type": "array", "items": item}},
    }


def _dedup_schema() -> dict[str, Any]:
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "verdict", "reason"],
        "properties": {
            "id": {"type": "string"},
            "verdict": {"type": "string", "enum": ["distinct", "duplicate", "uncertain"]},
            "reason": {"type": "string"},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["comparisons"],
        "properties": {"comparisons": {"type": "array", "items": item}},
    }


def _generate_schema(accessory_ids: list[str]) -> dict[str, Any]:
    def choice(key: str) -> dict[str, Any]:
        return {"type": "string", "enum": CHOICES[key].split()}

    def many(key: str) -> dict[str, Any]:
        return {"type": "array", "items": choice(key)}

    muscles = {"type": "array", "items": {"type": "string", "enum": sorted(g.MUSCLE_GROUPS)}}
    acc_items = {"type": "string", "enum": accessory_ids} if accessory_ids else {"type": "string"}
    item = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "name", "exerciseType", "requiredAccessoryEquipmentIds", "bodyWeightPercentage",
            "muscleGroups", "secondaryMuscleGroups",
            "setupCue", "executionCue", "jointAction", "commonMistake", "family",
            "patterns", "planes", "laterality", "support", "bench", "progression",
            "stabilizers", "focus", "demands", "preparation",
        ],
        "properties": {
            "name": {"type": "string"},
            "exerciseType": {"type": "string", "enum": sorted(g.EXERCISE_TYPES)},
            "requiredAccessoryEquipmentIds": {"type": "array", "items": acc_items},
            "bodyWeightPercentage": {"type": ["number", "null"]},
            "muscleGroups": muscles,
            "secondaryMuscleGroups": muscles,
            "setupCue": {"type": "string"},
            "executionCue": {"type": "string"},
            "jointAction": {"type": "string"},
            "commonMistake": {"type": "string"},
            "family": {"type": "string"},
            "patterns": many("patterns"),
            "planes": many("planes"),
            "laterality": choice("laterality"),
            "support": choice("support"),
            "bench": {"type": ["string", "null"], "enum": [*CHOICES["bench"].split(), None]},
            "progression": many("progression"),
            "stabilizers": many("stabilizers"),
            "focus": many("focus"),
            "demands": many("demands"),
            "preparation": {"type": ["string", "null"], "enum": [*CHOICES["preparation"].split(), None]},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["exercises"],
        "properties": {"exercises": {"type": "array", "items": item}},
    }


def _equipment_summary(equipment: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for key in ("equipments", "accessoryEquipments"):
        for item in equipment.get(key, []):
            out.append({
                "name": item.get("name"),
                "type": item.get("type"),
                "capabilities": sorted(item.get("capabilities") or []),
            })
    return out


def audit_entries(
    entries: list[dict[str, Any]],
    equipment: dict[str, Any],
    client: Any,
    *,
    caller: Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]] | None = None,
    batch_size: int = 8,
    max_workers: int = 4,
    reasoning_effort: str | None = None,
    model: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Run direct batched blind audit on normalized entries with binary-split resilience."""
    schema = _audit_schema()
    gear_summary = _equipment_summary(equipment)
    batches = [entries[i:i + batch_size] for i in range(0, len(entries), batch_size)]

    def run_batch(batch: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        payload = {"equipmentInventory": gear_summary, "exercises": batch}
        messages = [
            {"role": "system", "content": AUDIT_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            result = _json_call(
                client,
                messages,
                schema,
                caller=caller,
                max_tokens=16384 if reasoning_effort else 4096,
                reasoning_effort=reasoning_effort,
                model=model,
            )
        except Exception:
            if len(batch) == 1:
                raise
            mid = len(batch) // 2
            return {**run_batch(batch[:mid]), **run_batch(batch[mid:])}
        by_id = {r["id"]: r for r in result.get("reviews", []) if isinstance(r, dict) and "id" in r}
        for row in batch:
            by_id.setdefault(row["id"], {"id": row["id"], "verdict": "repair", "reason": "Missing audit verdict"})
        return by_id

    merged: dict[str, dict[str, Any]] = {}
    if max_workers <= 1 or len(batches) <= 1:
        for batch in batches:
            merged.update(run_batch(batch))
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(batches))) as pool:
            for part in pool.map(run_batch, batches):
                merged.update(part)
    return merged


def _row_to_audit_entry(row: dict[str, Any], items: dict[str, dict[str, Any]]) -> dict[str, Any]:
    inferred = (row.get("planningProfile") or {}).get("inferred", {})
    linked = [row.get("equipmentId"), *row.get("requiredAccessoryEquipmentIds", ())]
    return {
        "id": row["id"],
        "name": row["name"],
        "equipment": [items[k]["name"] for k in linked if k and k in items],
        "tracking": row["exerciseType"],
        "setupCue": inferred.get("setupCue", ""),
        "executionCue": inferred.get("executionCue", ""),
        "primaryMuscles": sorted(row.get("muscleGroups") or []),
    }


def repair_rows(
    flagged: list[tuple[dict[str, Any], str]],
    equipment: dict[str, Any],
    items: dict[str, dict[str, Any]],
    client: Any,
    *,
    caller: Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]] | None = None,
    batch_size: int = 6,
    max_workers: int = 4,
) -> dict[str, dict[str, Any]]:
    """Run 1-shot targeted repair on flagged exercises."""
    if not flagged:
        return {}
    schema = _repair_schema()
    gear_summary = _equipment_summary(equipment)
    batches = [flagged[i:i + batch_size] for i in range(0, len(flagged), batch_size)]

    def run_batch(batch: list[tuple[dict[str, Any], str]]) -> dict[str, dict[str, Any]]:
        payload = {
            "equipmentInventory": gear_summary,
            "allowedMuscleGroups": sorted(g.MUSCLE_GROUPS),
            "exercises": [
                {
                    **_row_to_audit_entry(row, items),
                    "secondaryMuscles": sorted(row.get("secondaryMuscleGroups") or []),
                    "issueToFix": reason,
                }
                for row, reason in batch
            ],
        }
        messages = [
            {"role": "system", "content": REPAIR_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = _json_call(client, messages, schema, caller=caller, max_tokens=4096)
        return {r["id"]: r for r in result.get("repairs", []) if isinstance(r, dict) and "id" in r}

    repaired: dict[str, dict[str, Any]] = {}
    if max_workers <= 1 or len(batches) <= 1:
        for batch in batches:
            repaired.update(run_batch(batch))
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(batches))) as pool:
            for part in pool.map(run_batch, batches):
                repaired.update(part)
    return repaired


def check_duplicates(
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    items: dict[str, dict[str, Any]],
    client: Any,
    *,
    caller: Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]] | None = None,
    batch_size: int = 8,
    max_workers: int = 4,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Batched pairwise duplicate adjudication on shortlisted neighbor pairs."""
    if not pairs:
        return {}
    schema = _dedup_schema()
    indexed = [(f"P{i}", a, b) for i, (a, b) in enumerate(pairs)]
    batches = [indexed[i:i + batch_size] for i in range(0, len(indexed), batch_size)]

    def run_batch(batch: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> dict[tuple[str, str], dict[str, Any]]:
        payload = {
            "pairs": [
                {
                    "id": pid,
                    "candidate": _row_to_audit_entry(a, items),
                    "peer": _row_to_audit_entry(b, items),
                }
                for pid, a, b in batch
            ]
        }
        messages = [
            {"role": "system", "content": DEDUP_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = _json_call(client, messages, schema, caller=caller, max_tokens=4096)
        by_pid = {r["id"]: r for r in result.get("comparisons", []) if isinstance(r, dict) and "id" in r}
        return {
            (a["id"], b["id"]): by_pid.get(pid, {"id": pid, "verdict": "uncertain", "reason": "Missing comparison"})
            for pid, a, b in batch
        }

    out: dict[tuple[str, str], dict[str, Any]] = {}
    if max_workers <= 1 or len(batches) <= 1:
        for batch in batches:
            out.update(run_batch(batch))
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(batches))) as pool:
            for part in pool.map(run_batch, batches):
                out.update(part)
    return out


def _build_definition(
    raw: dict[str, Any],
    primary_id: str | None,
    equipment: dict[str, Any],
    items: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    candidate_input = {
        "name": raw["name"],
        "exerciseType": raw["exerciseType"],
        "equipmentId": primary_id,
        "requiredAccessoryEquipmentIds": list(raw.get("requiredAccessoryEquipmentIds") or []),
        "bodyWeightPercentage": raw.get("bodyWeightPercentage"),
    }
    candidate = g._validate_candidate(candidate_input, equipment, {primary_id} if primary_id else None, primary_id is None)
    primary_muscles = list(dict.fromkeys(raw.get("muscleGroups") or []))
    secondary_muscles = [m for m in dict.fromkeys(raw.get("secondaryMuscleGroups") or []) if m not in primary_muscles]
    row = g._validate_definition(
        dict(candidate, muscleGroups=primary_muscles, secondaryMuscleGroups=secondary_muscles),
        candidate,
        equipment,
    )
    gear = _resource_facts(row, items, {})
    facts = dict(name=row["name"], type=row["exerciseType"], muscles=muscle_participation(row), **gear)
    inferred = {k: raw[k] for k in FIELDS if raw.get(k) not in (None, [], "")}
    profile = dict(
        version=VERSION,
        binding=binding(row, inventory=items),
        derived=facts,
        sourced={},
        inferred=inferred,
        unresolved=[],
        review="independent_pass",
    )
    _reconcile(profile)
    row["planningProfile"] = profile
    bind_requirements(row, items)
    validate_profile(row["planningProfile"], row, items)
    return row


def _apply_repair(
    row: dict[str, Any],
    patch: dict[str, Any],
    equipment: dict[str, Any],
    items: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    updated = deepcopy(row)
    primary_muscles = list(dict.fromkeys(patch.get("muscleGroups") or updated["muscleGroups"]))
    secondary_muscles = [
        m for m in dict.fromkeys(patch.get("secondaryMuscleGroups") or []) if m not in primary_muscles
    ]
    updated["muscleGroups"] = primary_muscles
    updated["secondaryMuscleGroups"] = secondary_muscles
    updated["id"] = g.build_exercise_definition_id(updated)
    profile = updated["planningProfile"]
    profile["inferred"]["setupCue"] = patch.get("setupCue") or profile["inferred"]["setupCue"]
    profile["inferred"]["executionCue"] = patch.get("executionCue") or profile["inferred"]["executionCue"]
    profile["derived"]["muscles"] = muscle_participation(updated)
    profile["binding"] = binding(updated, inventory=items)
    _reconcile(profile)
    bind_requirements(updated, items)
    validate_profile(profile, updated, items)
    return updated


def _shortlist_duplicate_pairs(
    candidates: list[dict[str, Any]],
    existing: list[dict[str, Any]],
    items: dict[str, dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    pool = [*existing, *candidates]
    if len(pool) < 2:
        return []
    try:
        neighbors = semantic_neighbors.shortlist(pool, limit=4)
    except Exception:
        # Offline/no-model fallback: pair same physical setup items.
        neighbors = {}
        for row in pool:
            setup = physical_setup(row, items)
            neighbors[row["id"]] = [
                other["id"] for other in pool if other["id"] != row["id"] and physical_setup(other, items) == setup
            ][:4]
    by_id = {r["id"]: r for r in pool}
    prior = {r["id"]: r for r in existing}
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for row in candidates:
        rid = row["id"]
        r_setup = physical_setup(row, items)
        for peer_id in sorted(neighbors.get(rid, ())):
            peer = prior.get(peer_id)
            if peer is None or physical_setup(peer, items) != r_setup:
                continue
            key = (rid, peer_id)
            if key not in seen_pairs:
                seen_pairs.add(key)
                pairs.append((row, peer))
        prior[rid] = row
    return pairs


def generate_direct_library(
    client: Any,
    equipment: dict[str, Any],
    request: str = "",
    *,
    base_library: dict[str, Any] | None = None,
    aliases: dict[str, str] | None = None,
    max_workers: int = 4,
    max_definitions: int = 0,
    coverage_report: dict[str, Any] | None = None,
    caller: Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the 3-stage direct-structured pipeline and return a schema-v2 library."""
    report = coverage_report if coverage_report is not None else {}
    items = g._all_equipment_items(equipment)
    update = Update(base_library, equipment, aliases) if base_library is not None else None
    existing = list(update.retained) if update is not None else []
    if update is not None:
        report["update"] = {"retained": [r["name"] for r in existing]}

    accessories = equipment.get("accessoryEquipments", [])
    accessory_ids = [a["id"] for a in accessories]
    scopes: list[tuple[str | None, dict[str, Any] | None]] = [
        (eq["id"], eq) for eq in equipment.get("equipments", [])
    ]
    if accessories:
        scopes.append((None, None))

    def index_line(row: dict[str, Any]) -> str:
        inf = (row.get("planningProfile") or {}).get("inferred", {})
        acc = [items[k]["name"] for k in row.get("requiredAccessoryEquipmentIds", ()) if k in items]
        pat = ",".join(inf.get("patterns") or ())
        lat = inf.get("laterality") or ""
        return f"{row['name']} | {row['exerciseType']} | acc={acc} | {pat} | {lat}"

    # Stage 1: Coherent structured generation per scope.
    def generate_scope(scope: tuple[str | None, dict[str, Any] | None]) -> list[tuple[str | None, dict[str, Any]]]:
        primary_id, primary = scope
        scoped_existing = [index_line(r) for r in existing if r.get("equipmentId") == primary_id]
        payload = {
            "request": request,
            "primaryEquipment": (
                {"id": primary["id"], "name": primary["name"], "type": primary["type"],
                 "capabilities": sorted(primary.get("capabilities") or [])}
                if primary else None
            ),
            "requireAtLeastOneAccessory": primary is None,
            "availableAccessories": [
                {"id": a["id"], "name": a["name"], "capabilities": sorted(a.get("capabilities") or [])}
                for a in accessories
            ],
            "existingExercises": scoped_existing,
            "allowedMuscleGroups": sorted(g.MUSCLE_GROUPS),
            "planningVocabulary": {k: v.split() for k, v in CHOICES.items()},
        }
        messages = [
            {"role": "system", "content": GENERATE_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        raw = _json_call(client, messages, _generate_schema(accessory_ids), caller=caller, max_tokens=16384)
        return [(primary_id, item) for item in raw.get("exercises", []) if isinstance(item, dict)]

    raw_items: list[tuple[str | None, dict[str, Any]]] = []
    if max_workers <= 1 or len(scopes) <= 1:
        for scope in scopes:
            raw_items.extend(generate_scope(scope))
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(scopes))) as pool:
            for part in pool.map(generate_scope, scopes):
                raw_items.extend(part)

    # Stage 2: Deterministic validation & canonical dedup (0 LLM calls).
    def _token_setup_key(row: dict[str, Any]) -> tuple[tuple[str, ...], Any, Any, Any]:
        label, primary, supports = selection_key(row, items)
        tracking = row.get("exerciseType")
        mode = "TIMED" if tracking in ("COUNTUP", "COUNTDOWN") else tracking
        return tuple(sorted(label.split())), primary, supports, mode

    deterministic_rejected: list[str] = []
    valid_rows: list[dict[str, Any]] = []
    seen_ids = {r["id"] for r in existing}
    seen_setups = {selection_key(r, items) for r in existing}
    seen_token_setups = {_token_setup_key(r) for r in existing}
    for primary_id, raw in raw_items:
        try:
            row = _build_definition(raw, primary_id, equipment, items)
        except Exception as exc:
            deterministic_rejected.append(f"{raw.get('name', '?')}: {exc}")
            continue
        setup_key = selection_key(row, items)
        token_key = _token_setup_key(row)
        if row["id"] in seen_ids or setup_key in seen_setups or token_key in seen_token_setups:
            deterministic_rejected.append(f"{row['name']}: duplicate setup")
            continue
        gaps = physical_requirements.issues(row, equipment)
        conflicts = movement_contract.equipment_checks(row, items, pending=gaps)
        if conflicts or gaps:
            deterministic_rejected.append(f"{row['name']}: {'; '.join(conflicts + gaps)}")
            continue
        if update is not None and not update.select(row):
            deterministic_rejected.append(f"{row['name']}: already retained")
            continue
        seen_ids.add(row["id"])
        seen_setups.add(setup_key)
        seen_token_setups.add(token_key)
        valid_rows.append(row)

    if max_definitions and len(valid_rows) > max_definitions:
        valid_rows = valid_rows[:max_definitions]

    report["directPipeline"] = True
    report["selected"] = [r["name"] for r in valid_rows]
    report["deterministicRejected"] = deterministic_rejected

    # Stage 3a: Direct blind audit.
    audits = audit_entries(
        [_row_to_audit_entry(r, items) for r in valid_rows],
        equipment,
        client,
        caller=caller,
        max_workers=max_workers,
    )
    passed: list[dict[str, Any]] = []
    to_repair: list[tuple[dict[str, Any], str]] = []
    decisions: dict[str, str] = {}
    holds: dict[str, list[str]] = {}
    review_queue: list[dict[str, Any]] = []

    for row in valid_rows:
        review = audits[row["id"]]
        verdict = review["verdict"]
        if verdict == "pass":
            passed.append(row)
        elif verdict == "repair":
            to_repair.append((row, review.get("reason") or "Unspecified gap"))
        else:
            decisions[row["id"]] = "REJECT"
            holds[row["id"]] = [review.get("reason") or "Rejected by direct audit"]

    # Stage 3b: 1-shot targeted repair + single re-audit of repaired items.
    repaired_candidates: list[dict[str, Any]] = []
    if to_repair:
        patches = repair_rows(to_repair, equipment, items, client, caller=caller, max_workers=max_workers)
        for row, orig_reason in to_repair:
            patch = patches.get(row["id"])
            if not patch:
                decisions[row["id"]] = "REVIEW"
                holds[row["id"]] = [orig_reason]
                review_queue.append({"definition": row, "reasons": [orig_reason]})
                continue
            try:
                fixed = _apply_repair(row, patch, equipment, items)
                gaps = physical_requirements.issues(fixed, equipment)
                conflicts = movement_contract.equipment_checks(fixed, items, pending=gaps)
                if conflicts or gaps:
                    raise ValueError("; ".join(conflicts + gaps))
                repaired_candidates.append(fixed)
            except Exception as exc:
                decisions[row["id"]] = "REVIEW"
                holds[row["id"]] = [f"{orig_reason} (repair failed: {exc})"]
                review_queue.append({"definition": row, "reasons": holds[row["id"]]})

        if repaired_candidates:
            re_audits = audit_entries(
                [_row_to_audit_entry(r, items) for r in repaired_candidates],
                equipment,
                client,
                caller=caller,
                max_workers=max_workers,
            )
            for row in repaired_candidates:
                rev = re_audits[row["id"]]
                if rev["verdict"] == "pass":
                    passed.append(row)
                else:
                    status = "REJECT" if rev["verdict"] == "reject" else "REVIEW"
                    decisions[row["id"]] = status
                    holds[row["id"]] = [rev.get("reason") or "Did not pass post-repair audit"]
                    if status == "REVIEW":
                        review_queue.append({"definition": row, "reasons": holds[row["id"]]})

    # Stage 3c: Batched pairwise duplicate adjudication on shortlisted neighbor pairs.
    dup_pairs = _shortlist_duplicate_pairs(passed, existing, items)
    dup_results = check_duplicates(dup_pairs, items, client, caller=caller, max_workers=max_workers)
    final_rows: list[dict[str, Any]] = []
    for row in passed:
        rid = row["id"]
        dup_reasons = [
            res.get("reason") or "Duplicate movement"
            for (cand_id, _peer_id), res in dup_results.items()
            if cand_id == rid and res.get("verdict") == "duplicate"
        ]
        unc_reasons = [
            res.get("reason") or "Uncertain overlap"
            for (cand_id, _peer_id), res in dup_results.items()
            if cand_id == rid and res.get("verdict") == "uncertain"
        ]
        if dup_reasons:
            decisions[rid] = "REJECT"
            holds[rid] = dup_reasons
        elif unc_reasons:
            decisions[rid] = "REVIEW"
            holds[rid] = unc_reasons
            review_queue.append({"definition": row, "reasons": unc_reasons})
        else:
            decisions[rid] = "PASS"
            final_rows.append(row)

    report["publicationDecisions"] = decisions
    report["publicationHolds"] = holds
    report["reviewQueue"] = review_queue
    report["published"] = [r["name"] for r in final_rows]
    report["unresolved"] = sorted(set(report["selected"]) - set(report["published"]))

    if update is not None:
        return update.publish(final_rows)
    return g._library_payload(final_rows, equipment, [], [])
