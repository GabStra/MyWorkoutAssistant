"""Flag physical setup conflicts that survive schema validation.

A schema-v2 definition omits the inventory's implementUsage and requiredCapabilities.
Use explicit movement cues and capabilities of the linked gear only. A flag can
mean missing evidence, so it must not trigger an automatic equipment substitution.
"""

import re

from workout_generator_pkg.exercise_naming import name_key, setup_name_key
from .movement_catalogue import MOVEMENTS


_SUPPORTS = {
    (rule["primary"], setup_name_key(rule["name"], rule["primary"])): rule["supports"]
    for rule in MOVEMENTS if rule["supports"]
}


_ONE_ARM = re.compile(r"\b(?:single|one) (?:arm|armed|hand|handed)\b")
_ONE_IMPLEMENT = re.compile(r"\b(?:single dumbbell|one dumbbell|goblet|turkish get ?up|suitcase carry|concentration curl|leg (?:curl|extension))\b")
_TWO_IMPLEMENTS = re.compile(r"\b(?:(?:two|dual|double) dumbbells?|dumbbell pair|pair of dumbbells)\b")
_DECLINE_BENCH = re.compile(r"\bdecline\b.*\b(?:bench|press|fly|flye|sit ?up|crunch|pullover)\b")
_CABLE_FLY = re.compile(r"\b(?:fly|flye|flies|flyes|crossover|cross over)\b")


def issues(row: dict, equipment: dict) -> list[str]:
    """Return reasons to hold an ambiguous or unsupported setup for review."""
    from .generator import _all_equipment_items, _capabilities_for_equipment_ids, _linked_equipment_ids

    label = name_key(row.get("name") or "")
    primary = row.get("equipmentId")
    items = _all_equipment_items(equipment)
    kind = items.get(primary, {}).get("type")
    linked = _linked_equipment_ids(row)
    reasons = _movement_issues(row, label, kind, items)

    # A bench press explicitly specifies its support. A row can instead be
    # performed unsupported, so catalogue examples alone are not constraints.
    slots = _SUPPORTS.get((kind, setup_name_key(row.get("name") or "", kind)), ())
    if slots and "bench press" in label:
        supports = linked - {primary}
        capabilities = _capabilities_for_equipment_ids(equipment, supports)
        required = {cap for slot in slots for cap in slot}
        # A legacy, untyped accessory can be reviewed as an ordinary flat
        # bench. Never infer a rack or incline/decline setting this way.
        if any(not items.get(key, {}).get("capabilities") for key in supports):
            required.discard("FLAT_BENCH")
        if len(supports) < len(slots) or not required <= capabilities:
            requirements = ", ".join(" + ".join(slot) for slot in slots)
            reasons.append(f"Verify catalogue support requirements on linked accessories: {requirements}.")

    # A unilateral leg stance does not determine the number of hand-held loads.
    if kind == "DUMBBELLS" and (
        _ONE_ARM.search(label) or (_ONE_IMPLEMENT.search(label) and not _TWO_IMPLEMENTS.search(label))
    ):
        reasons.append("Paired dumbbell load conflicts with a likely single-implement movement. Verify quantity.")
    if kind == "DUMBBELL" and _TWO_IMPLEMENTS.search(label):
        reasons.append("The movement specifies a dumbbell pair but links a single dumbbell.")

    if _DECLINE_BENCH.search(label) and not re.search(r"\bpush ?up\b", label):
        if "DECLINE_BENCH" not in _capabilities_for_equipment_ids(equipment, linked):
            reasons.append("Linked equipment does not declare DECLINE_BENCH.")

    unilateral = _ONE_ARM.search(label) or "unilateral" in label.split()
    if kind == "PLATELOADEDCABLE" and _CABLE_FLY.search(label) and not unilateral:
        # A second station elsewhere in the inventory does not establish a dual setup.
        missing = {"SECOND_CABLE_STATION", "DUAL_HANDLE_SUPPLY"} - _capabilities_for_equipment_ids(
            equipment, {primary}
        )
        if missing:
            reasons.append("Confirm a single-arm variant or supply bilateral cable capabilities " +
                           ", ".join(sorted(missing)) + ".")

    if re.search(r"\bmuscle ?up\b", label) and not re.search(r"\b(?:support hold|false grip hang)\b", label):
        if "OVER_IMPLEMENT_TRANSITION_CLEARANCE" not in _capabilities_for_equipment_ids(equipment, linked):
            reasons.append("A muscle-up needs OVER_IMPLEMENT_TRANSITION_CLEARANCE on the linked support.")
    return reasons


# These checks hold ambiguous setups for review. A linked accessory must itself
# carry the rating or fixture. A capability elsewhere in the room is irrelevant.
def _movement_issues(row, label, kind, items):
    inferred = (row.get("planningProfile") or {}).get("inferred") or {}
    cues = " ".join(inferred.get(k) or "" for k in ("setupCue", "executionCue"))
    cues = re.sub(r"[^a-z0-9]+", " ", cues.casefold()).strip()
    supports = [items.get(key, {}) for key in row.get("requiredAccessoryEquipmentIds", [])]
    reasons = []

    def equipped(*required):
        return any(set(required) <= set(item.get("capabilities", [])) for item in supports)

    if re.search(r"\b(?:box jump|depth (?:jump|drop)|drop jump|jump onto (?:a )?bench)\b", label):
        if not equipped("IMPACT_RATED_PLATFORM"):
            reasons.append("Jump or drop requires a linked IMPACT_RATED_PLATFORM. Bench settings do not confirm a landing rating.")
    if re.search(r"\b(?:ab wheel|ab roller|rollout wheel)\b", label) and re.search(r"\bknee tucks?\b", label):
        if not equipped("CORE_ROLLER", "ROLLER_FOOT_STRAPS"):
            reasons.append("A feet-on-wheel knee tuck requires ROLLER_FOOT_STRAPS on the linked CORE_ROLLER.")

    if kind == "BARBELL" and not re.search(r"\b(?:one arm|single arm|landmine)\b", label):
        if re.search(r"\b(?:lateral raises?|rear (?:delt|deltoid) fly(?:e|es)?|reverse flye?)\b", label):
            reasons.append("A fixed two-hand bar cannot spread the hands independently. Specify a different grip or movement.")
        if re.search(r"\bincline\b.*\bcurls?\b", label) and not re.search(r"\b(?:prone|chest down|spider)\b", label + " " + cues):
            reasons.append("Verify bar clearance around the thighs and incline bench or specify a prone spider curl.")

    if kind in {"DUMBBELL", "DUMBBELLS"}:
        if kind == "DUMBBELL" and re.search(r"\b(?:dumbbells|dbs|two dumbbell|(?:one |a )?dumbbell (?:in each|per) hand|one in each hand)\b", cues):
            reasons.append("Instructions describe two dumbbells but the linked load is a single dumbbell.")
        if kind == "DUMBBELLS" and (
            re.search(r"\b(?:one|single) dumbbell\b(?! (?:in each|each|per) hand)", cues)
            or re.search(r"\b(?:a |the )?dumbbell (?:beside one hand|across|with both hands|in both hands)\b", cues)
            or (inferred.get("laterality") == "unilateral" and "dumbbell" in cues.split()
                and "dumbbells" not in cues.split() and "carry" in label.split())
        ):
            reasons.append("Instructions describe one dumbbell but tracking charges a pair. Verify implement count.")
        if "plank" in label.split() and ("weighted" in label.split() or re.search(r"\bdumbbell on (?:the )?(?:upper )?back\b", cues)):
            reasons.append("Verify hands-free placement and retention of the back load before programming a weighted plank.")

    if kind == "WEIGHTVEST" and re.search(
        r"\b(?:reverse hyper ?extensions?|dead bugs?|donkey kicks?|lying (?:straight )?leg raises?|"
        r"reverse crunch(?:es)?|side lying hip (?:abduction|adduction))\b", label
    ):
        reasons.append("The vest loads the supported torso while the limbs or pelvis move. Verify that it resists the intended action.")

    if kind == "CARDIO_MACHINE" and re.search(r"\b(?:bike|cycling|pedaling|pedalling|cycle)\b", label):
        if re.search(r"\b(?:reverse|backwards?|hands free|hover)\b", label) or re.search(
            r"\b(?:hands off (?:the )?(?:handle)?bars|release (?:both )?hands from (?:the )?(?:handle)?bars|"
            r"pedal backwards?|(?:stable|fixed) hover)\b", cues
        ):
            reasons.append("Exclude reverse pedaling, unsupported riding and fixed hovers from automatic cycling drills.")
    return reasons


def require_supported(rows, equipment):
    """Fail closed for publication paths that cannot return a partial library."""
    for row in rows:
        reasons = issues(row, equipment)
        if reasons:
            raise ValueError(f"{row['name']}: {' '.join(reasons)}")
