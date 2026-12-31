"""From a workout-plan exercise to an approved motion contract. No I/O and no model transport: a caller passes a client.

The model only picks closed-enum values and writes bounded sentences. Identity, equipment and
digests come from the plan and this module. Approval is a separate, explicit act on a review document.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from ..contracts import BODY_LINES, Execution, digest
from ..implements import FREE_WEIGHTS, HELD_KINDS, WORN, accessory_kind, primary_kind
from ..contacts import CONTACT_FIELDS
from .contract import MAX_PHASES, POSE_ENUMS, TEXT_MAX, TEXT_MIN, is_trusted_definition
from .equipment import MOTION_VIEWS, motion_view
from .policy import REQUEST_TIMEOUT_S
from .reply import extract_json

REVIEW_SCHEMA = 1
POLICY_VERSION = 1
ENUMS: dict[str, tuple[str, ...]] = {
    "movementType": ("repetition", "cyclic", "hold", "carry", "transition_sequence"),
    "completionMode": ("return_to_start", "distinct_end_state", "stable_hold", "active_travel",
                       "representative_cycle", "alternating_pair"),
    "groundContactMode": ("continuous", "intermittent", "none"),
    "implementSupportMode": ("hands_only", "body_supported", "mixed", "external", "none"),
    "handRelationship": ("rigid_pair", "independent", "single", "none"),
    "primaryAxis": ("vertical", "horizontal", "lateral", "rotational", "none"),
    "motionPattern": ("joint_travel", "body_translation", "rotation", "static_hold"),
    "arms": ("mirrored", "unconstrained"),
    "legs": ("mirrored", "unconstrained"),
    "torso": ("sagittal", "unconstrained"),
    "stance": ("stationary_bilateral", "unconstrained"),
}
# The one body position the model chooses; support and trunk orientation follow from it, so they cannot disagree.
BODY_POSITIONS: dict[str, tuple[str, str]] = {
    "standing": ("standing", "upright"), "standing_hinged": ("standing", "hinged"),
    "seated": ("seated", "upright"), "seated_hinged": ("seated", "hinged"), "seated_reclined": ("seated", "any"),
    "kneeling": ("kneeling", "upright"), "kneeling_on_hands": ("kneeling", "horizontal"),
    "lying_on_back": ("lying", "horizontal"), "lying_inclined": ("lying", "any"),
    "lying_face_down": ("lying", "horizontal"), "lying_on_side": ("lying", "horizontal"),
    "plank_on_hands_or_forearms": ("any", "horizontal"), "hanging": ("hanging", "upright"),
}
# Positions in which the feet can stand planted; elsewhere they trail, hang or rest on their toes.
SEATED_OR_SUPINE = ("seated", "seated_hinged", "seated_reclined", "lying_on_back", "lying_inclined")
FEET_PLANTABLE = ("standing", "standing_hinged", *SEATED_OR_SUPINE)
# What a position rests on when both its ends name it: (position prefix, contact part).
POSITION_BEARS = (("standing", "foot"), ("kneeling", "knee"))
# The plan counts these in repetitions, so they move; its holds are timed exercise types.
COUNTED_TYPES = ("WEIGHT", "BODY_WEIGHT")
CHOSEN_POSE = ("handHeight", "kneeState", "stance")  # the pose constraints a body position does not settle
# Where a barbell is carried. Every barbell definition states it: reconstruction cannot be trusted to show it.
BAR_POSITIONS = ("upper_back", "front_rack", "in_hands", "other")
NO_BAR_POSITION = "barbell definition has no barPosition; draft it again with the definition command"
# Where the pulley is, seen from the person. Motion alone cannot show it: a press resisting rotation moves
# straight forward while the cable pulls from the side.
CABLE_CHOICES = {"cableFrom": ("front", "behind", "side"), "cableHeight": ("high", "middle", "low"),
                 "cableHandle": ("bar", "single")}
GRIP_CHOICES = {"grip": ("neutral", "pronated", "supinated")}
# Which camera shows the movement. The model says which way the limbs travel; the view follows from that.
TRAVEL_VIEWS = {"sideways": "front", "forward_backward": "side", "both": "either", "none": "either"}
REGIONS = ("upper_limb", "lower_limb", "torso", "hips")
MAX_CONTACTS = 8
SENTENCES = ("definingAction", "validStartState", "validEndState")
EXECUTION_KEYS = ("arms", "legs", "torso", "stance")


class DefinitionError(ValueError):
    """The plan, the model reply or the reviewed document cannot yield a trustworthy definition."""


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# What a plan's planning profile says about performing the exercise: (section, key).
CUES = (("inferred", "setupCue"), ("inferred", "executionCue"), ("inferred", "jointAction"), ("inferred", "support"),
        ("inferred", "bench"), ("reviewedExecution", "limbMode"))


def _cues(item: Mapping) -> dict:
    profile = item.get("planningProfile") or {}
    sections = {"inferred": profile.get("inferred"),
                "reviewedExecution": (profile.get("sourced") or {}).get("reviewedExecution")}
    return {key: sections[section][key] for section, key in CUES if (sections[section] or {}).get(key)}


def list_exercises(plan: Mapping) -> list[dict]:
    """Every exercise definition of a plan with its resolved equipment."""
    primary = {e["id"]: e for e in plan.get("equipments", [])}
    accessories = {e["id"]: e for e in plan.get("accessoryEquipments", [])}
    rows = []
    for item in plan.get("exerciseDefinitions", []):
        equipment_id = item.get("equipmentId")
        ids = item.get("requiredAccessoryEquipmentIds") or []
        missing = [i for i in ids if i not in accessories] + \
            ([equipment_id] if equipment_id and equipment_id not in primary else [])
        if missing:
            raise DefinitionError(f"{item.get('name')}: plan references unknown equipment {missing}")

        def brief(row):
            return {k: row.get(k) for k in ("id", "type", "name")}

        rows.append({"id": item["id"], "name": item["name"], "exerciseType": item.get("exerciseType"),
                     "equipmentId": equipment_id,
                     "primaryEquipment": brief(primary[equipment_id]) if equipment_id else None,
                     "requiredAccessories": [brief(accessories[i]) for i in ids],
                     "muscleGroups": item.get("muscleGroups", []),
                     "secondaryMuscleGroups": item.get("secondaryMuscleGroups", []),
                     "planCues": _cues(item)})
    return rows


def find_exercise(plan: Mapping, query: str) -> dict:
    """Exactly one exercise by id, name or slug."""
    matches = [r for r in list_exercises(plan) if query in (r["id"], r["name"], slug(r["name"]))]
    if len(matches) != 1:
        raise DefinitionError(f"'{query}' matches {len(matches)} plan exercises")
    return matches[0]


def _uses_barbell(primary: Mapping | None) -> bool:
    return bool(primary) and primary.get("type") == "BARBELL"


def _uses_cable(primary: Mapping | None) -> bool:
    return bool(primary) and primary.get("type") in ("CABLE", "PLATELOADEDCABLE")


def _uses_dumbbell(primary: Mapping | None) -> bool:
    return bool(primary) and str(primary.get("type", "")).startswith("DUMBBELL")


def draft_schema(exercise: Mapping) -> dict:
    text = {"type": "string", "minLength": TEXT_MIN, "maxLength": TEXT_MAX}

    def enum(values):
        return {"type": "string", "enum": list(values)}

    pose = {"type": "object", "properties": {k: enum(POSE_ENUMS[k]) for k in CHOSEN_POSE},
            "required": list(CHOSEN_POSE)}
    choices = dict(ENUMS)
    if exercise.get("exerciseType") in COUNTED_TYPES:
        choices["completionMode"] = tuple(v for v in ENUMS["completionMode"] if v != "stable_hold")
        choices["movementType"] = tuple(v for v in ENUMS["movementType"] if v != "hold")
    # A grammar-constrained reply is written in this order, and the model does not reason before it: the sentences
    # come first so that the choices follow from a description of the movement.
    properties = {**{k: text for k in SENTENCES},
                  "requiredPhases": {"type": "array", "items": text, "minItems": 1, "maxItems": MAX_PHASES},
                  "startPosition": enum(BODY_POSITIONS), "endPosition": enum(BODY_POSITIONS),
                  **{k: enum(v) for k, v in choices.items()},
                  "contacts": {"type": "array", "maxItems": MAX_CONTACTS, "items": {
                      "type": "object", "additionalProperties": False, "required": list(CONTACT_FIELDS),
                      "properties": {k: enum(v) for k, v in CONTACT_FIELDS.items()}}},
                  "startPoseConstraints": pose, "endPoseConstraints": pose}
    if _uses_barbell(exercise["primaryEquipment"]):
        properties["barPosition"] = enum(BAR_POSITIONS)
    if _uses_cable(exercise["primaryEquipment"]):
        properties.update({k: enum(v) for k, v in CABLE_CHOICES.items()})
    if _uses_dumbbell(exercise["primaryEquipment"]):
        properties.update({k: enum(v) for k, v in GRIP_CHOICES.items()})
    return {"type": "object", "properties": properties, "required": list(properties)}


BAR_PROMPT = ("barPosition is where the barbell is carried: 'upper_back' resting behind the neck, 'front_rack' "
              "resting on the front of the shoulders, 'in_hands' when the arms alone carry it (hanging, rowed or "
              "pressed), 'other' for any other support such as the hips.\n")


CABLE_PROMPT = ("cableFrom is where the pulley stands, seen from the person: 'front', 'behind' or 'side' (the person "
                "stands side-on to it). cableHeight is the pulley's height: 'high' when the cable comes down to the "
                "hands from above the head (also when the person kneels or sits below it), 'middle' around the chest "
                "or waist, 'low' near the floor. cableHandle is 'single' when both hands clasp one handle, "
                "else 'bar' (a bar, rope or one handle per hand).\n")
GRIP_PROMPT = ("grip is how the palms face on the weights: 'neutral' facing each other or the body (also a lateral "
               "raise performed thumbs forward), 'pronated' or 'supinated' when the handles lie across the body.\n")


def draft_prompt(exercise: Mapping) -> str:
    facts = {k: exercise[k] for k in ("name", "exerciseType", "primaryEquipment", "requiredAccessories", "muscleGroups")}
    if exercise.get("planCues"):
        facts["planCues"] = exercise["planCues"]
    return ("Define how this exercise is correctly performed, for one demonstration repetition. Reply with JSON "
            "matching the schema.\n"
            "arms/legs 'mirrored' only when both sides must move identically at the same time. torso 'sagittal' "
            "only when the trunk neither twists nor leans sideways. stance 'stationary_bilateral' only when both "
            "feet stay planted throughout. contacts lists every place where the body touches something that matters: "
            "which part, one or both, on what (onBodyPart only when on is 'body', else 'none'), whether it bears "
            "weight, grips or only touches, and whether that lasts throughout or only part of a repetition. List "
            "different targets of the same part separately. Never say left or right. completionMode 'return_to_start' when a repetition ends where it began, "
            "'stable_hold' for a static hold such as an isometric position.\n"
            "startPosition/endPosition are the body position at the start and end of the demonstration; for a "
            "hold both are the held position, not how it is entered. The seated positions are only for a body whose "
            "weight rests on a seat: seated for an upright torso, seated_hinged for a forward lean from the hips. A "
            "forward lean on the feet is standing_hinged, and a body carried by the hands from above is hanging. "
            "validStartState and validEndState are each a sentence describing the posture in words, never a "
            "position name. definingAction is one or two short complete "
            "sentences under 220 characters that never describe the same limb two ways. planCues, when given, are the "
            "plan's own instructions for this exercise: every choice must agree with them.\n"
            + (BAR_PROMPT if _uses_barbell(exercise["primaryEquipment"]) else "")
            + (CABLE_PROMPT if _uses_cable(exercise["primaryEquipment"]) else "")
            + (GRIP_PROMPT if _uses_dumbbell(exercise["primaryEquipment"]) else "")
            + json.dumps(facts, sort_keys=True))


def cable_setup(exercise: Mapping) -> tuple[str, dict] | None:
    """``(prompt, schema)`` asking only where the pulley stands, for an exercise on a cable; else ``None``.

    Asked among all the other choices, a small model puts a pulley above or below the person at 'middle'.
    """
    if not _uses_cable(exercise["primaryEquipment"]):
        return None
    facts = {k: exercise[k] for k in ("name", "primaryEquipment", "requiredAccessories", "muscleGroups")}
    if exercise.get("planCues"):
        facts["planCues"] = exercise["planCues"]
    schema = {"type": "object", "additionalProperties": False, "required": list(CABLE_CHOICES),
              "properties": {k: {"type": "string", "enum": list(v)} for k, v in CABLE_CHOICES.items()}}
    return ("Set up the cable machine for this exercise. Reply with JSON matching the schema.\n" + CABLE_PROMPT
            + json.dumps(facts, sort_keys=True)), schema


def _checked(reply: Mapping, barbell: bool, cable: bool = False, pair: bool = False) -> dict:
    """The model's choices, each re-validated against the schema (the server's grammar is not trusted)."""
    if not isinstance(reply, Mapping):
        raise DefinitionError("model reply is not an object")
    out: dict[str, Any] = {}
    for key, allowed in ENUMS.items():
        if reply.get(key) not in allowed:
            raise DefinitionError(f"{key} must be one of {allowed}, got {reply.get(key)!r}")
        out[key] = reply[key]
    for key in SENTENCES:
        out[key] = _sentence(key, reply.get(key))
    if not out["definingAction"].endswith((".", "!", "?")):
        raise DefinitionError("definingAction is cut off: write shorter complete sentences ending with a period")
    for key in ("validStartState", "validEndState"):
        if " " not in out[key]:
            raise DefinitionError(f"{key} must be a sentence describing the posture, not the name '{out[key]}'")
    phases = reply.get("requiredPhases")
    if not isinstance(phases, list) or not 1 <= len(phases) <= MAX_PHASES:
        raise DefinitionError("requiredPhases must list 1 to 8 phases")
    out["requiredPhases"] = [_sentence("requiredPhases", p) for p in phases]
    rows = reply.get("contacts")
    if not isinstance(rows, list) or len(rows) > MAX_CONTACTS or any(
            not isinstance(row, Mapping) or set(row) != set(CONTACT_FIELDS)
            or any(row[k] not in allowed for k, allowed in CONTACT_FIELDS.items()) for row in rows):
        raise DefinitionError(f"contacts must be a list of at most {MAX_CONTACTS} rows of {tuple(CONTACT_FIELDS)}")
    out["contacts"] = [dict(row) for row in {tuple(sorted(row.items())): row for row in rows}.values()
                       if not _self_contact(row)]
    for key in ("primaryMovingRegions", "referenceRegions"):
        values = reply.get(key, [])  # not asked: measured from the selected cut (movement.py)
        if not isinstance(values, list) or any(v not in REGIONS for v in values):
            raise DefinitionError(f"{key} must only contain {REGIONS}")
        out[key] = list(dict.fromkeys(values))
    for key in ("startPoseConstraints", "endPoseConstraints"):
        pose = reply.get(key)
        position = reply.get(key.removesuffix("PoseConstraints") + "Position")
        if position not in BODY_POSITIONS:
            raise DefinitionError(f"{key[:-len('PoseConstraints')]}Position must be one of {tuple(BODY_POSITIONS)}")
        if not isinstance(pose, Mapping) or any(pose.get(k) not in POSE_ENUMS[k] for k in CHOSEN_POSE):
            raise DefinitionError(f"{key} must choose every pose constraint")
        out[key] = _pose(position, pose)
    start, end = reply["startPosition"], reply["endPosition"]
    if barbell and reply.get("barPosition") != "other" and not any(
            row["part"] == "hand" and row["on"] == "bar" for row in out["contacts"]):  # a barbell is held
        out["contacts"].append({"part": "hand", "count": "both", "on": "bar", "onBodyPart": "none",
                                "role": "grips", "when": "throughout"})
    if barbell or pair or (cable and reply.get("cableHandle") == "single"):  # hands holding the load cannot also carry the body
        out["contacts"] = [row for row in out["contacts"] if not (row["part"] == "hand" and row["role"] == "bears"
                                                                 and row["on"] in ("floor", "body"))]
        start, end = ("kneeling" if p == "kneeling_on_hands" else p for p in (start, end))
        for key, position in (("startPoseConstraints", start), ("endPoseConstraints", end)):
            out[key] = _pose(position, reply[key])
    _apply_position(out, start, end)
    # A non-standing exercise with no declared floor foot contact cannot require a stationary standing stance.
    if ({start, end} & {"lying_on_back", "lying_inclined", "lying_face_down", "lying_on_side",
                        "plank_on_hands_or_forearms", "hanging"}
            and out.get("stance") == "stationary_bilateral"
            and not any(r.get("part") == "foot" and r.get("on") == "floor" for r in out["contacts"])):
        out["stance"] = "unconstrained"
    # A carry translates the body across space, so its stance is unconstrained.
    # (``completionMode='active_travel'`` is currently rejected as unsupported by the orchestrator.)
    if (out.get("movementType") == "carry" or out.get("completionMode") == "active_travel") \
            and out.get("stance") == "stationary_bilateral":
        out["stance"] = "unconstrained"
    if barbell:
        if reply.get("barPosition") not in BAR_POSITIONS:
            raise DefinitionError(f"barPosition must be one of {BAR_POSITIONS}, got {reply.get('barPosition')!r}")
        out["barPosition"] = reply["barPosition"]
        if {start, end} & {"lying_on_back", "lying_inclined"}:
            out["barPosition"] = "in_hands"  # a lying body cannot carry the bar on its shoulders (incl. glute bridge)
    for key, allowed in CABLE_CHOICES.items() if cable else ():
        if key == "cableHandle" and key not in reply:  # definitions approved before it was asked
            continue
        if reply.get(key) not in allowed:
            raise DefinitionError(f"{key} must be one of {allowed}, got {reply.get(key)!r}")
        out[key] = reply[key]
    for key, allowed in {**GRIP_CHOICES, "motionView": MOTION_VIEWS, "bodyLine": BODY_LINES}.items():
        if key in reply:
            if reply[key] not in allowed:
                raise DefinitionError(f"{key} must be one of {allowed}, got {reply[key]!r}")
            out[key] = reply[key]
    return out


def _self_contact(row: Mapping) -> bool:
    """A part resting on nothing but itself: it says nothing about what touches what."""
    return row["on"] == "body" and (row["onBodyPart"] == "none"
                                    or (row["onBodyPart"] == row["part"] and row["count"] == "both"))


def _pose(position: str, chosen: Mapping) -> dict:
    support, orientation = BODY_POSITIONS[position]
    pose = {"supportMode": support, "torsoOrientation": orientation, **{k: chosen[k] for k in CHOSEN_POSE}}
    if support == "lying" or position.startswith("plank"):
        pose["stance"] = "any"  # foot width is a standing idea
    if position in ("lying_on_side", "lying_face_down", "plank_on_hands_or_forearms"):
        pose["handHeight"] = "any"  # hands or forearms are on the floor, not at a body height
    return pose


def _apply_position(choice: dict, start: str, end: str) -> None:
    """Settle the choices that the body position already decides."""
    if choice["completionMode"] == "stable_hold" and start != end:
        raise DefinitionError("a hold has one position: startPosition must equal endPosition")
    if "lying_on_side" in (start, end):  # one side bears the body: the sides cannot be required to match
        choice.update(arms="unconstrained", legs="unconstrained", stance="unconstrained")
        choice["contacts"] = [{**row, "count": "one"} if row["on"] == "floor" else row  # one side is above
                              for row in choice["contacts"]]
    for prefix, part in POSITION_BEARS:
        rows = [row for row in choice["contacts"] if row["part"] == part]
        if (start.startswith(prefix) and end.startswith(prefix)
                and not any(row["on"] in ("floor", "bench_or_box") for row in rows)):
            choice["contacts"] = [*(row for row in choice["contacts"] if row not in rows),
                                  {"part": part, "count": "both", "on": "floor", "onBodyPart": "none",
                                   "role": "bears", "when": "throughout"}]
    feet = [row for row in choice["contacts"] if row["part"] in ("foot", "toes")]
    if any(row["on"] == "floor" for row in feet):  # feet on the floor under a supported body: the knees bend
        for key, position in (("startPoseConstraints", start), ("endPoseConstraints", end)):
            if position in SEATED_OR_SUPINE:
                choice[key]["kneeState"] = "flexed"
    elif not feet:  # nothing says where the feet are, so a seated or lying body's knees are not prescribed
        for key, position in (("startPoseConstraints", start), ("endPoseConstraints", end)):
            if position in SEATED_OR_SUPINE:
                choice[key]["kneeState"] = "any"
    if not {start, end} <= set(FEET_PLANTABLE):
        choice["stance"] = "unconstrained"
    if choice["groundContactMode"] == "none" and "hanging" not in (start, end):
        choice["groundContactMode"] = "continuous"


def _sentence(key: str, value: Any) -> str:
    text = str(value or "").strip()
    if not TEXT_MIN <= len(text) <= TEXT_MAX:
        raise DefinitionError(f"{key} must be {TEXT_MIN} to {TEXT_MAX} characters")
    return text


def build_contract(exercise: Mapping, reply: Mapping) -> dict:
    """Assemble the unapproved contract: plan identity plus the model's validated choices."""
    choice = _checked(reply, _uses_barbell(exercise["primaryEquipment"]),
                      _uses_cable(exercise["primaryEquipment"]),
                      (exercise["primaryEquipment"] or {}).get("type") == "DUMBBELLS")
    returns = choice["completionMode"] == "return_to_start"
    execution = {k: choice.pop(k) for k in EXECUTION_KEYS}
    if (exercise.get("planCues") or {}).get("limbMode") == "unilateral":  # reviewed by the plan: one side works
        execution.update(arms="unconstrained", legs="unconstrained", torso="unconstrained", stance="unconstrained")
    primary = exercise["primaryEquipment"]
    from ..contracts import normalize_execution
    execution = normalize_execution(execution, {"exerciseName": exercise.get("name")})
    if primary and primary["type"] == "DUMBBELL" and execution["arms"] == "mirrored":
        choice["handRelationship"] = "rigid_pair"  # both arms move alike and there is one weight: they share it
    if primary and primary_kind(primary) == "BIKE":  # the pedals carry the feet round: nothing stands planted
        execution["stance"] = "unconstrained"
    Execution(**execution)  # the same vocabulary the movement engine accepts
    definition = {"definingAction": choice["definingAction"], "completionMode": choice["completionMode"],
                  "variantQualifiers": [], "bilateralExecution": execution, "source": "manual",
                  "contacts": choice.pop("contacts")}
    if "barPosition" in choice:
        definition["barPosition"] = choice["barPosition"]
    definition.update({k: choice[k] for k in (*CABLE_CHOICES, *GRIP_CHOICES, "motionView", "bodyLine") if k in choice})
    observable = {"schemaVersion": 1, "primaryMovingRegions": choice["primaryMovingRegions"],
                  "referenceRegions": choice["referenceRegions"], "primaryAxis": choice.pop("primaryAxis"),
                  "motionPattern": choice.pop("motionPattern"), "requiresReturnToStart": returns,
                  "mustShowFullCycle": choice["completionMode"] != "stable_hold",
                  "mustBeVisibleRegions": list(dict.fromkeys(choice["primaryMovingRegions"]
                                                             + choice["referenceRegions"]))}
    context = {"exerciseDefinition": definition, "primaryEquipment": exercise["primaryEquipment"],
               "requiredAccessories": exercise["requiredAccessories"], "exerciseType": exercise["exerciseType"],
               "equipmentId": exercise["equipmentId"],
               "requiredAccessoryEquipmentIds": [a["id"] for a in exercise["requiredAccessories"]],
               "muscleGroups": exercise["muscleGroups"],
               "secondaryMuscleGroups": exercise["secondaryMuscleGroups"]}
    if exercise["primaryEquipment"] is None:
        del context["equipmentId"]
    from ..contracts import preflight_contract
    return preflight_contract({
        "schemaVersion": 1, "enabled": True, "status": "proposed", "source": "llm",
        "contractPolicyVersion": POLICY_VERSION, "exerciseName": exercise["name"], "motionContext": context,
        "requiresReturnToStart": returns, "bilateralExecution": execution,
        "observableMotionSpec": observable, **choice,
    })


TRAVEL_PROMPT = (
    "travel is the direction in which the working joints move the limbs, described in the body's own frame whatever "
    "the body position: 'sideways' when arms or legs move out away from the body's midline to the left and right "
    "(abduction, adduction, side bending, lateral squats); 'forward_backward' only when the movement is strictly "
    "in the sagittal plane ahead of or behind the trunk (hinging, lunges, hip raises, rows); 'both' when the "
    "movement is primarily vertical, multi-plane, diagonal, or locomotion (overhead/shoulder presses, curls, shrugs, "
    "carries, walking, compound lifts) so either front or side view shows it; 'none' for a motionless hold.\n"
    "Judge only the path of the limbs that move. Using one side of the body, or a supporting hand, does not make a "
    "movement sideways.\nReply with JSON matching the schema.\n")
TRAVEL_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["travel"],
                 "properties": {"travel": {"type": "string", "enum": list(TRAVEL_VIEWS)}}}

_EITHER_VIEW_TERMS = (
    "carry", "walk", "overhead press", "shoulder press", "z press", "push press",
    "split jerk", "shrug", "curl to ", "squat to ", "diagonal",
    "chin-up", "chin up", "pull-up", "pull up", "thruster", "goblet squat",
    "calf raise", "knee raise", "skull crusher", "pin press", "floor press",
    "floor triceps press", "front raise", "flat bench fly", "rear delt fly",
    "reverse fly", "clamshell", "lateral lunge",
)
_FRONT_VIEW_TERMS = ("lateral squat", "side lunge")


def normalize_motion_view(view: str, contract: Mapping | None) -> str:
    """Correct over-strict ``side`` or ``front`` views on vertical, multi-plane, carrying or fly exercises."""
    if not contract or view not in ("side", "front"):
        return view
    label = f"{contract.get('exerciseKey') or ''} {contract.get('exerciseName') or ''}".lower()
    if view == "side" and any(term in label for term in _FRONT_VIEW_TERMS):
        return "front"
    if any(term in label for term in _EITHER_VIEW_TERMS):
        return "either"
    return view


def ensure_motion_view(contract: dict, client, timeout_s: float = REQUEST_TIMEOUT_S) -> str:
    """Fill a missing ``motionView`` into the contract's definition, in place, and return it.

    ``client`` is a ``LlamaCppClient`` (its replies are cached across runs) or the definition command's model.
    A contract without a definition is left alone. Raises ``ClientError`` or ``DefinitionError``.
    """
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition")
    if not definition or definition.get("motionView") in MOTION_VIEWS:
        if definition and definition.get("motionView") in MOTION_VIEWS:
            definition["motionView"] = normalize_motion_view(definition["motionView"], contract)
        return motion_view(contract)
    if contract.get("completionMode") == "stable_hold":  # nothing travels, any camera shows a hold
        definition["motionView"] = "either"
        return "either"
    facts = {"name": contract.get("exerciseName"), "definingAction": definition.get("definingAction"),
             "equipment": (context.get("primaryEquipment") or {}).get("type"),
             "accessories": [a.get("name") for a in context.get("requiredAccessories") or []]}
    prompt = TRAVEL_PROMPT + json.dumps(facts, sort_keys=True)
    if hasattr(client, "shaped"):
        reply = client.shaped(TRAVEL_SCHEMA).ask(prompt, [], timeout_s)
    else:
        reply = client.ask(prompt, timeout_s=timeout_s, schema=TRAVEL_SCHEMA)
    data = extract_json(reply)
    travel = data.get("travel") if isinstance(data, dict) else None
    if travel not in TRAVEL_VIEWS:
        raise DefinitionError(f"travel must be one of {tuple(TRAVEL_VIEWS)}, got {travel!r}")
    definition["motionView"] = normalize_motion_view(TRAVEL_VIEWS[travel], contract)
    return definition["motionView"]


def accessory_kinds(exercise: Mapping) -> dict[str, str]:
    """Suggested geometry for generic accessories. A person confirms it; an unknown accessory stays unmapped."""
    return {a["id"]: accessory_kind(a["name"]) for a in exercise["requiredAccessories"]
            if a["type"] == "ACCESSORY" and accessory_kind(a["name"])}


def review_document(exercise: Mapping, contract: dict) -> dict:
    """The file a person reads and may edit before approving."""
    return {"schemaVersion": REVIEW_SCHEMA, "status": "pending_review",
            "exercise": {"id": exercise["id"], "name": exercise["name"]},
            "accessoryKinds": accessory_kinds(exercise), "contract": contract}


def review_digest(review: Mapping) -> str:
    """Identity of exactly what is being approved, including any hand edits."""
    return digest({"exercise": review["exercise"], "accessoryKinds": review["accessoryKinds"],
                   "contract": review["contract"]})


def consistency_problems(contract: Mapping) -> list[str]:
    """Contradictions that would be rejected downstream, reported before approval."""
    try:
        definition = contract["motionContext"]["exerciseDefinition"]
        problems = [f"{key} differs between contract and definition"
                    for key in ("completionMode", "definingAction", "bilateralExecution")
                    if contract[key] != definition[key]]
        Execution(**definition["bilateralExecution"])
        if (_uses_barbell(contract["motionContext"].get("primaryEquipment"))
                and definition.get("barPosition") not in BAR_POSITIONS):
            problems.append(NO_BAR_POSITION)
        if contract["completionMode"] not in ENUMS["completionMode"]:
            problems.append("unknown completionMode")
        if (contract["motionContext"].get("exerciseType") in COUNTED_TYPES
                and contract["completionMode"] == "stable_hold"):
            problems.append("an exercise counted in repetitions is not a hold")
        if contract["requiresReturnToStart"] != (contract["completionMode"] == "return_to_start"):
            problems.append("requiresReturnToStart contradicts completionMode")
        for key in SENTENCES:
            _sentence(key, contract[key])
    except (KeyError, TypeError, ValueError) as exc:
        return [f"invalid contract: {exc}"]
    return problems


def generation_gaps(contract: Mapping, kinds: Mapping[str, str]) -> list[str]:
    """Why the v2 movement engine could not generate this exercise yet (approval is still allowed)."""
    gaps = []
    if contract["completionMode"] not in ("return_to_start", "alternating_pair", "stable_hold"):
        gaps.append(f"completionMode {contract['completionMode']} is not supported")
    context = contract["motionContext"]
    primary = context.get("primaryEquipment")
    if primary and primary_kind(primary) not in (*FREE_WEIGHTS, *HELD_KINDS, *WORN, "BIKE"):
        gaps.append(f"equipment geometry {primary['type']} is not supported")
    if context.get("exerciseDefinition", {}).get("barPosition") == "other":
        gaps.append("barPosition 'other' is not supported")
    gaps.extend(f"accessory '{a['name']}' has no geometry" for a in context.get("requiredAccessories", [])
                if a["type"] == "ACCESSORY" and a["id"] not in kinds)
    return gaps


def approve(review: Mapping, confirmation: str, approved_at_utc: str) -> dict:
    """Return the approved contract. ``confirmation`` must quote the digest of the document as it stands."""
    if review.get("schemaVersion") != REVIEW_SCHEMA or review.get("status") != "pending_review":
        raise DefinitionError("not a pending review document")
    current = review_digest(review)
    if len(confirmation) < 12 or not current.startswith(confirmation):
        raise DefinitionError("confirmation does not match this review (was it edited since you read it?)")
    contract = json.loads(json.dumps(review["contract"]))
    problems = consistency_problems(contract)
    if problems:
        raise DefinitionError("; ".join(problems))
    definition = contract["motionContext"]["exerciseDefinition"]
    definition["review"] = {"status": "approved", "approvedAtUtc": approved_at_utc,
                            "reviewArtifactSha256": current,
                            "proposalContractSha256": digest(review["contract"])}
    contract["status"] = "approved"
    if not is_trusted_definition(definition):
        raise DefinitionError("approved definition is not trusted downstream")
    return contract
