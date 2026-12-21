"""Construct search terms and prompts from exercise identity and movement requirements."""
from __future__ import annotations

from dataclasses import replace as dataclass_replace
import json
import re
from typing import Any, Iterable

from ..discovery_contract import (
    ExerciseEntry, cleaned_contract_string, cleaned_contract_string_list,
    equipment_prefix_normalized_variants, exercise_motion_contract_for_prompt,
    exercise_motion_contract_is_usable, normalize_exercise_completion_mode,
    normalize_exercise_name, slugify,
)
from ..discovery_vision import clamp_score, coerce_float


YOUTUBE_QUERY_EQUIPMENT_PREFIXES = (
    "barbell",
    "dumbbell",
    "kettlebell",
    "cable",
    "machine",
    "smith machine",
)
YOUTUBE_QUERY_LOAD_PREFIXES = (
    "weighted",
    "loaded",
    "bodyweight",
    "body weight",
)
YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("spin bike", ("Indoor Cycling", "Stationary Bike", "Spinning Bike")),
)
EXERCISE_NAME_REWRITE_RULES: dict[str, tuple[str, str]] = {}
EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES = (
    *YOUTUBE_QUERY_EQUIPMENT_PREFIXES,
    "ez bar",
    "trap bar",
    "weighted",
)
EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY = {
    "barbell": "Barbell",
    "dumbbell": "Dumbbell",
    "kettlebell": "Kettlebell",
    "cable": "Cable",
    "machine": "Machine",
    "smith machine": "Smith Machine",
    "ez bar": "EZ Bar",
    "trap bar": "Trap Bar",
    "weighted": "Weighted",
}


def rewrite_equipment_qualified_exercise_name(name: str) -> tuple[str, str | None]:
    exercise_name = re.sub(r"\s+", " ", str(name)).strip()
    if not exercise_name:
        return exercise_name, None
    normalized = normalize_exercise_name(exercise_name)
    replacement = EXERCISE_NAME_REWRITE_RULES.get(normalized)
    if replacement is not None:
        rewritten_name, reason = replacement
        return rewritten_name, reason
    for prefix in EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES:
        normalized_prefix = normalize_exercise_name(prefix)
        if not normalized.startswith(f"{normalized_prefix} "):
            continue
        base_exercise = normalized[len(normalized_prefix) + 1 :].strip()
        replacement = EXERCISE_NAME_REWRITE_RULES.get(base_exercise)
        if replacement is None:
            continue
        rewritten_base, reason = replacement
        display_prefix = EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY.get(
            normalized_prefix,
            " ".join(part.capitalize() for part in normalized_prefix.split()),
        )
        return f"{display_prefix} {rewritten_base}", reason
    return exercise_name, None


def build_exercise_name_rewrite_prompt(exercise: ExerciseEntry) -> str:
    source_name = exercise.source_name or exercise.name
    equipment_qualified_name = exercise.equipment_qualified_name or exercise.name
    return (
        "Rewrite a workout-plan exercise target into the common English movement name used for YouTube exercise demos.\n"
        "Only rewrite when the target is ambiguous, muscle-group-only, shorthand, or not the common movement name.\n"
        "If the target is already a concrete exercise movement, keep it unchanged.\n"
        "Preserve all defining qualifiers: equipment, loaded/unloaded, stance, support, side, incline/decline, grip, and unilateral terms.\n"
        "Do not add a variant such as seated, machine, smith-machine, assisted, banded, single-leg, or grip-specific unless it is already implied by the input.\n"
        "If unsure, set rewriteNeeded false and return the input name.\n"
        "Muscle-group-only targets should be rewritten to a common movement name only when the movement identity is unambiguous in gym context.\n"
        "When the equipment-qualified name is a more precise version of the source name, prefer that precise name without adding unrelated qualifiers.\n"
        "Return JSON only with this schema: "
        "{\"canonicalExerciseName\": string, \"rewriteNeeded\": boolean, \"confidence\": number, \"reason\": string}.\n"
        f"sourceExerciseName: {source_name}\n"
        f"equipmentQualifiedExerciseName: {equipment_qualified_name}\n"
    )


def normalize_exercise_name_rewrite_payload(
    payload: dict[str, Any],
    *,
    exercise: ExerciseEntry,
) -> tuple[str, float, str | None, bool]:
    input_name = exercise.equipment_qualified_name or exercise.name
    canonical = payload.get("canonicalExerciseName")
    if not isinstance(canonical, str) or not canonical.strip():
        canonical = payload.get("canonicalName")
    if not isinstance(canonical, str) or not canonical.strip():
        canonical = input_name
    canonical = sanitize_rewritten_exercise_name(canonical) or input_name
    confidence = coerce_float(payload.get("confidence"))
    if confidence is None:
        confidence = coerce_float(payload.get("score"))
    confidence = clamp_score(0.0 if confidence is None else confidence)
    rewrite_needed = bool(payload.get("rewriteNeeded"))
    reason = cleaned_contract_string(payload.get("reason"), 180)
    return canonical, confidence, reason, rewrite_needed


def sanitize_rewritten_exercise_name(value: str) -> str | None:
    text = re.sub(r"\s+", " ", str(value)).strip().strip("'\"")
    if not text or len(text) > 90:
        return None
    if "http://" in text.lower() or "https://" in text.lower():
        return None
    normalized = normalize_exercise_name(text)
    if not normalized or normalized in {"unknown", "not sure", "n a", "none"}:
        return None
    return " ".join(part for part in text.split())


def apply_exercise_name_rewrite(
    exercise: ExerciseEntry,
    rewritten_name: str,
    reason: str,
    payload: dict[str, Any],
    *,
    source: str,
) -> tuple[ExerciseEntry, dict[str, Any]]:
    cleaned_name = sanitize_rewritten_exercise_name(rewritten_name) or exercise.name
    rewritten = dataclass_replace(
        exercise,
        name=cleaned_name,
        slug=slugify(cleaned_name),
        name_rewrite_reason=reason,
    )
    payload.update(
        {
            "status": "rewritten",
            "source": source,
            "applied": True,
            "rewrittenExerciseName": cleaned_name,
            "reason": reason,
        }
    )
    return rewritten, payload


def preserve_rewrite_equipment_prefix(input_name: str, rewritten_name: str) -> str:
    normalized_input = normalize_exercise_name(input_name)
    normalized_rewrite = normalize_exercise_name(rewritten_name)
    for prefix in EXERCISE_NAME_REWRITE_EQUIPMENT_PREFIXES:
        normalized_prefix = normalize_exercise_name(prefix)
        if not normalized_input.startswith(f"{normalized_prefix} "):
            continue
        variants = equipment_prefix_normalized_variants(normalized_prefix)
        variants.add(normalized_prefix)
        if any(
            normalized_rewrite == variant or normalized_rewrite.startswith(f"{variant} ") or f" {variant} " in f" {normalized_rewrite} "
            for variant in variants
        ):
            return rewritten_name
        display_prefix = EXERCISE_NAME_REWRITE_EQUIPMENT_DISPLAY.get(
            normalized_prefix,
            " ".join(part.capitalize() for part in normalized_prefix.split()),
        )
        return f"{display_prefix} {rewritten_name}"
    return rewritten_name


def build_youtube_queries(exercise_name: str) -> list[str]:
    base = exercise_name.strip()
    base_term = quote_youtube_search_term(base)
    exclusions = build_youtube_query_exclusion_suffix(base)
    queries = [
        f"{base_term} shorts{exclusions}",
        f"{base_term} #shorts{exclusions}",
        f"{base_term} full rep shorts{exclusions}",
        f"{base_term} exercise demonstration{exclusions}",
        f"{base_term} exercise demo full rep{exclusions}",
        f"{base_term} proper form{exclusions}",
        f"{base_term} three quarter view exercise{exclusions}",
        f"{base_term} side view exercise{exclusions}",
        f"{base_term} single person exercise demo{exclusions}",
    ]
    for alias in generic_youtube_query_aliases(base):
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} exercise demonstration{exclusions}",
                f"{alias_term} exercise demo full rep{exclusions}",
                f"{alias_term} side view exercise{exclusions}",
            ]
        )
    return merge_youtube_queries(queries)


def build_youtube_queries_with_contract_aliases(
    exercise_name: str,
    contract: dict[str, Any] | None,
) -> list[str]:
    aliases = youtube_query_aliases_from_contract(contract)
    queries = build_youtube_queries(exercise_name)
    strict_transition_review = exercise_motion_contract_requires_strict_source_review(contract)
    if strict_transition_review:
        queries = [query for query in queries if "shorts" not in query.casefold()]
    completion_mode = normalize_exercise_completion_mode(
        contract.get("completionMode") if isinstance(contract, dict) else None
    )
    mode_suffixes = youtube_query_suffixes_for_completion_mode(completion_mode)
    base_term = quote_youtube_search_term(exercise_name)
    contract_queries = [f"{base_term} {suffix}" for suffix in mode_suffixes]
    if strict_transition_review:
        strict_sequence_suffix = (
            "complete movement start to finish ending in the distinct end position"
            if completion_mode == "distinct_end_state"
            else "complete transition sequence start to finish and return to start"
        )
        contract_queries.insert(0, f"{base_term} {strict_sequence_suffix}")
        queries = [*contract_queries, *queries]
    else:
        queries.extend(contract_queries)
    for alias in aliases:
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} exercise demonstration",
                f"{alias_term} exercise demo full rep",
                f"{alias_term} three quarter view exercise",
                f"{alias_term} side view exercise",
                *[f"{alias_term} {suffix}" for suffix in mode_suffixes],
            ]
        )
    return merge_youtube_queries(queries)


def build_youtube_search_expansion_queries(
    exercise_name: str,
    contract: dict[str, Any] | None,
    *,
    existing_queries: Iterable[str],
    limit: int = 12,
) -> list[str]:
    aliases = [exercise_name, *youtube_query_aliases_from_contract(contract), *generic_youtube_query_aliases(exercise_name)]
    completion_mode = normalize_exercise_completion_mode(
        contract.get("completionMode") if isinstance(contract, dict) else None
    )
    mode_suffixes = youtube_query_suffixes_for_completion_mode(completion_mode)
    queries: list[str] = []
    for alias in aliases:
        alias_term = quote_youtube_search_term(alias)
        queries.extend(
            [
                f"{alias_term} strict form full rep",
                f"{alias_term} full range of motion exercise",
                f"{alias_term} three quarter angle full rep",
                f"{alias_term} continuous reps side angle",
                f"{alias_term} full body exercise demo",
                *[f"{alias_term} {suffix}" for suffix in mode_suffixes],
            ]
        )
    existing_keys = {
        normalize_search_query(strip_youtube_negative_search_terms(query)).casefold()
        for query in existing_queries
    }
    return [
        query
        for query in merge_youtube_queries(queries, limit=limit + len(existing_keys))
        if query.casefold() not in existing_keys
    ][:limit]


def youtube_query_suffixes_for_completion_mode(completion_mode: str | None) -> list[str]:
    if completion_mode == "stable_hold":
        return ["full body static hold demonstration", "isometric hold side view"]
    if completion_mode == "active_travel":
        return ["full body continuous carry demonstration", "continuous travel side view"]
    if completion_mode == "distinct_end_state":
        return ["complete transition start to finish", "full body transition demonstration"]
    if completion_mode == "alternating_pair":
        return ["both sides continuous demonstration", "left right full sequence"]
    if completion_mode in {"return_to_start", "representative_cycle"}:
        return ["one complete repetition start to finish", "full cycle side view"]
    return ["full body continuous demonstration"]


def youtube_query_aliases_from_contract(contract: dict[str, Any] | None) -> list[str]:
    if not exercise_motion_contract_is_usable(contract):
        return []
    return cleaned_contract_string_list(
        contract.get("youtubeQueryAliases"),
        limit=5,
        item_limit=80,
    )


def quote_youtube_search_term(term: str) -> str:
    normalized = re.sub(r"\s+", " ", str(term)).strip()
    if not normalized:
        return ""
    escaped = normalized.replace('"', "")
    return f'"{escaped}"'


def generic_youtube_query_aliases(exercise_name: str) -> list[str]:
    normalized = normalize_exercise_name(exercise_name)
    aliases: list[str] = []
    for prefix in (*YOUTUBE_QUERY_EQUIPMENT_PREFIXES, *YOUTUBE_QUERY_LOAD_PREFIXES):
        normalized_prefix = normalize_exercise_name(prefix)
        if normalized == normalized_prefix:
            continue
        if normalized.startswith(f"{normalized_prefix} "):
            stripped = normalized[len(normalized_prefix) + 1 :].strip()
            if stripped:
                aliases.append(stripped.title())
    aliases.extend(common_youtube_movement_aliases(normalized))
    aliases.extend(equipment_preserving_youtube_query_aliases(exercise_name))
    return aliases


def equipment_preserving_youtube_query_aliases(exercise_name: str) -> list[str]:
    normalized = normalize_exercise_name(exercise_name)
    aliases: list[str] = []
    for equipment_prefix, equipment_aliases in YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS:
        normalized_prefix = normalize_exercise_name(equipment_prefix)
        if not normalized.startswith(f"{normalized_prefix} "):
            continue
        action = normalized[len(normalized_prefix) + 1 :].strip()
        if not action:
            continue
        aliases.extend(f"{equipment_alias} {action.title()}" for equipment_alias in equipment_aliases)
    return aliases


def planned_query_preserves_target_action(exercise_name: str, query: str) -> bool:
    target_tokens = normalize_exercise_name(exercise_name).split()
    query_tokens = set(normalize_exercise_name(query).split())
    removable_prefix_tokens = {
        token
        for prefix in (*YOUTUBE_QUERY_EQUIPMENT_PREFIXES, *YOUTUBE_QUERY_LOAD_PREFIXES)
        for token in normalize_exercise_name(prefix).split()
    }
    for equipment_prefix, _aliases in YOUTUBE_QUERY_EQUIPMENT_SYNONYM_GROUPS:
        removable_prefix_tokens.update(normalize_exercise_name(equipment_prefix).split())
    action_tokens = [token for token in target_tokens if token not in removable_prefix_tokens]
    return not action_tokens or any(token in query_tokens for token in action_tokens)


def common_youtube_movement_aliases(normalized_exercise_name: str) -> list[str]:
    # Sanctioned name-based exception: these aliases only widen the YouTube
    # search-query vocabulary so common upload titles can be found. They never
    # influence motion logic, validation, or cut policy, which derive from the
    # exercise-motion contract.
    aliases: list[str] = []
    tokens = normalized_exercise_name.split()
    token_set = set(tokens)
    if "cable" in token_set and "crunch" in token_set and ("ab" in token_set or "abs" in token_set):
        aliases.extend(["Cable Crunch", "Kneeling Cable Crunch", "Cable Rope Crunch"])
    if "ab" in token_set and "wheel" in token_set:
        aliases.extend(["Ab Wheel", "Ab Wheel Rollout"])
    if "nordic" in token_set and "curl" in token_set:
        aliases.append("Nordic Curl")
    if "bent" in token_set and "over" in token_set and ("raise" in token_set or "raises" in token_set):
        aliases.extend(
            [
                "Bent Over Rear Delt Raise",
                "Bent Over Reverse Fly",
                "Dumbbell Reverse Fly",
                "Rear Delt Fly",
            ]
        )
    return aliases


def build_youtube_query_exclusion_suffix(exercise_name: str) -> str:
    return ""


def merge_youtube_queries(queries: Iterable[str], *, limit: int | None = None) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for query in queries:
        normalized = normalize_search_query(strip_youtube_negative_search_terms(query))
        if not normalized:
            continue
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(normalized)
        if limit is not None and len(merged) >= limit:
            break
    return merged


def normalize_search_query(query: str) -> str:
    normalized = re.sub(r"\s+", " ", str(query)).strip()
    if normalized.startswith(("http://", "https://")):
        return ""
    if len(normalized) <= 180:
        return normalized
    parts = normalized.split()
    trimmed: list[str] = []
    for part in parts:
        candidate = " ".join([*trimmed, part])
        if len(candidate) > 180:
            break
        trimmed.append(part)
    return " ".join(trimmed).strip()


def normalize_generated_youtube_query(query: str, *, exercise_name: str) -> str:
    return normalize_search_query(strip_youtube_negative_search_terms(query))


def strip_youtube_negative_search_terms(query: str) -> str:
    without_quoted_negatives = re.sub(r'(?:(?<=\s)|^)-"[^"]+"', " ", str(query))
    without_negatives = re.sub(r"(?:(?<=\s)|^)-\S+", " ", without_quoted_negatives)
    return re.sub(r"\s+", " ", without_negatives).strip()


def parse_youtube_query_planner_payload(
    raw: str,
    *,
    exercise_name: str,
    max_queries: int,
) -> list[str]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        from exercise_motion_pkg.segment_detection import extract_json_object

        extracted = extract_json_object(raw)
        payload = extracted if isinstance(extracted, dict) else {}
    if not isinstance(payload, dict):
        return []
    raw_title_aliases = payload.get("titleAliases")
    raw_queries = payload.get("queries")
    if not isinstance(raw_title_aliases, list):
        raw_title_aliases = []
    if not isinstance(raw_queries, list):
        raw_queries = []
    return merge_youtube_queries(
        [
            normalize_generated_youtube_query(query, exercise_name=exercise_name)
            for query in [*raw_title_aliases, *raw_queries]
            if isinstance(query, str)
        ],
        limit=max(0, max_queries),
    )


def build_youtube_query_planner_prompt(
    *,
    exercise_name: str,
    base_queries: list[str],
    max_queries: int,
    motion_context: dict[str, Any] | None = None,
    motion_contract: dict[str, Any] | None = None,
) -> str:
    planning_context = youtube_query_planning_context(
        motion_context=motion_context,
        motion_contract=motion_contract,
    )
    return (
        f"Target exercise: {exercise_name}\n"
        f"Exercise and movement context: {json.dumps(planning_context, ensure_ascii=False)}\n"
        f"Baseline queries already used: {json.dumps(base_queries)}\n"
        f"Return up to {max(1, max_queries)} additional YouTube searches total, split between concise title aliases "
        "and broader queries.\n"
        "Queries should favor videos that are good RECONSTRUCTION inputs: a single person, the whole relevant body "
        "or implement visible, static camera, continuous normal-speed repetitions, no camera cuts, and no "
        "nearby people or obstructions.\n"
        "Do not use '-' exclusion operators or any other negative YouTube search terms.\n"
        "Prefer exact quoted exercise names and exact common aliases. Avoid broad phrases that can match "
        "music, challenges, tutorials, commentary, or general workouts.\n"
        "Translate the requested movement into common coach, athlete, or gym terminology when the literal "
        "database name is unlikely to be used in video titles. Preserve the required equipment, body position, "
        "support mode, and meaningful variant qualifiers.\n"
        "Put the shortest natural title-style names in titleAliases, replacing "
        "database wording with common exercise and equipment synonyms where appropriate. Do not add source-quality "
        "suffixes to that first query. Use later queries for established coaching phrases or alternate common names. "
        "When both the equipment noun and action wording have common alternatives, cover both kinds of vocabulary "
        "across the returned queries instead of repeating one phrase.\n"
        "Before composing the response, identify the equipment phrase, the action phrase, and any distinctive variant "
        "term in the target. Replace a phrase only when you know an established domain synonym for it. Preserve an "
        "unfamiliar or specialized variant term across queries while varying known equipment or coaching-context terms. "
        "Never invent a title alias by converting a movement name into a literal anatomical description such as hip lift, "
        "arm movement, leg push, or standing pedal. It is valid to change only the equipment or domain wording when the "
        "action term is the distinctive searchable name.\n"
        "Every returned query must introduce at least one established movement alias or coaching phrase that "
        "does not appear in the target exercise name. Merely adding source-quality words such as demo, proper "
        "form, full rep, side view, single person, static camera, continuous motion, or no cuts is not an "
        "additional query. Return fewer queries or an empty list when no genuine terminology alternative exists.\n"
        "Examples of terminology translation: an indoor exercise bike may be called a spinning bike or stationary "
        "bike, while standing cycling may be called out-of-saddle cycling or a standing climb; rear-foot-elevated "
        "split squat is commonly called a Bulgarian split squat. "
        "Use examples only when their meaning and equipment match the target.\n"
        "If the target is a basic exercise name, generate queries for the basic/common version only. Do not add "
        "extra qualifier terms for grip, range, assistance, loading, machine/support style, angle, body position, "
        "side, limb count, tempo, or partial-only execution unless the target exercise already includes that qualifier.\n"
        "titleAliases must contain only compact names that could plausibly be a video title, without words such as "
        "demo, form, view, full rep, tutorial, or workout. Do not return URLs. Return JSON only: "
        "{\"titleAliases\": [\"...\"], \"queries\": [\"...\"]}."
    )


def build_deepseek_query_planner_prompt(
    *,
    exercise_name: str,
    base_queries: list[str],
    max_queries: int,
    motion_context: dict[str, Any] | None = None,
    motion_contract: dict[str, Any] | None = None,
) -> str:
    return build_youtube_query_planner_prompt(
        exercise_name=exercise_name,
        base_queries=base_queries,
        max_queries=max_queries,
        motion_context=motion_context,
        motion_contract=motion_contract,
    )


def youtube_query_planning_context(
    *,
    motion_context: dict[str, Any] | None,
    motion_contract: dict[str, Any] | None,
) -> dict[str, Any]:
    context = motion_context if isinstance(motion_context, dict) else {}
    contract = motion_contract if isinstance(motion_contract, dict) else {}
    contract = exercise_motion_contract_for_prompt(contract) or contract
    planning = {
        "primaryEquipment": context.get("primaryEquipment"),
        "requiredAccessories": context.get("requiredAccessories"),
        "exerciseType": context.get("exerciseType"),
        "movementType": contract.get("movementType"),
        "completionMode": contract.get("completionMode"),
        "validStartState": contract.get("validStartState"),
        "validEndState": contract.get("validEndState"),
        "requiredPhases": contract.get("requiredPhases"),
        "mustBeVisibleRegions": contract.get("mustBeVisibleRegions"),
        "bodySupportRequirements": contract.get("bodySupportRequirements"),
        "existingAliases": contract.get("youtubeQueryAliases"),
    }
    return {key: value for key, value in planning.items() if value is not None}


def parse_deepseek_query_payload(raw: str, *, max_queries: int) -> list[str]:
    return parse_youtube_query_planner_payload(
        raw,
        exercise_name="",
        max_queries=max_queries,
    )


def exercise_motion_contract_requires_strict_source_review(
    contract: dict[str, Any] | None,
) -> bool:
    """Prevent identity-only fallback for movements defined as ordered transitions."""
    if not isinstance(contract, dict):
        return False
    completion_mode = str(contract.get("completionMode") or "").strip().lower()
    if completion_mode == "distinct_end_state":
        return True
    movement_type = str(contract.get("movementType") or "").strip().lower()
    if movement_type == "transition_sequence":
        return True
    rejected_drafts = contract.get("rejectedDrafts")
    if not isinstance(rejected_drafts, list):
        return False
    return any(
        isinstance(draft, dict)
        and isinstance(draft.get("contract"), dict)
        and (
            str(draft["contract"].get("movementType") or "").strip().lower()
            == "transition_sequence"
            or str(draft["contract"].get("completionMode") or "").strip().lower()
            == "distinct_end_state"
        )
        for draft in rejected_drafts
    )
