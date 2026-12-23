"""Hard equipment gate: the model counts what it sees, code compares it with the approved definition.

A video with other implements (kind or number) or without the defined bench, rack, cable or rings is rejected,
whether it was found by search or supplied by the user. A hand the frames never show is not a mismatch.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Mapping, Sequence

from exercise_motion_v2.discovery.reply import extract_json

HELD = ("nothing", "dumbbell", "kettlebell", "barbell", "cable_handle", "rings_or_straps", "other")
COUNTS = ("dumbbells", "handsSeen", "emptyHandsSeen")
FLAGS = ("sideView", "sharedWeight", "benchUsed", "rackSeen")
FIELDS = {"held": {"enum": list(HELD)}, "dumbbells": {"type": "integer", "minimum": 0, "maximum": 4},
          **{key: {"type": "integer", "minimum": 0, "maximum": 2} for key in ("handsSeen", "emptyHandsSeen")},
          **{flag: {"type": "boolean"} for flag in FLAGS}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": list(FIELDS), "properties": FIELDS}
# Asked alone, never naming the exercise or what it needs: told that two dumbbells were required, the model
# reported a second one in an empty hand. It counts only hands it sees: in a side view the far hand hides
# behind the near one, and "how many hands are empty" then came back as 1.
ASK = ("Count only what is visible in the picture. sideView: the person is seen from the side, so one side "
       "of the body largely covers the other. held: what the person's hands hold (a bar or grip attached "
       "to a cable is cable_handle; rings or straps hanging from above are rings_or_straps). dumbbells: how many "
       "dumbbells are there in the person's hands. handsSeen: how many of the person's hands can you actually "
       "see. emptyHandsSeen: how many of those hold nothing. sharedWeight: true only if both "
       "hands grip the very same physical object; false when each hand has its own, even if they look identical. "
       "benchUsed: the person sits, lies, leans or rests a foot on a bench or box. rackSeen: a squat rack or "
       "stand is visible.")
LOOKS = 4  # frames asked one at a time: several in one request were answered worse
TIMEOUT_S = 180.0


def observe(client, frames: Sequence[bytes]) -> dict:
    """What ``LOOKS`` spread frames show, each judged alone; the middle or most common answer wins."""
    looker = client.shaped(SCHEMA) if hasattr(client, "shaped") else client
    picks = sorted({round(i * (len(frames) - 1) / (LOOKS - 1)) for i in range(LOOKS)}) if frames else []
    with ThreadPoolExecutor(LOOKS) as pool:  # one frame per request still, sent together
        replies = list(pool.map(lambda i: extract_json(looker.ask(ASK, [frames[i]], TIMEOUT_S)), picks))
    replies = [r for r in replies if isinstance(r, dict) and all(key in r for key in FIELDS)]
    if not replies:
        return {}
    seen = {}
    for key in FIELDS:
        values = [r[key] for r in replies]
        if key in COUNTS:
            seen[key] = int(sorted(values)[len(values) // 2])
        else:
            seen[key] = max(values, key=values.count)
    return seen


def _requirements(contract: Mapping) -> tuple[str, list[str], bool, bool]:
    """(primary kind, accessory names, single cable handle, trunk on the floor)."""
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition") or {}
    kind = str((context.get("primaryEquipment") or {}).get("type") or "").upper()
    names = [str(a.get("name") or "").lower() for a in context.get("requiredAccessories") or []]
    floor = any(c.get("on") == "floor" and c.get("part") in ("upper_back", "hip")
                for c in definition.get("contacts") or [])
    return kind, names, definition.get("cableHandle") == "single", floor


def mismatch(contract: Mapping, seen: Mapping) -> list[str]:
    """Why the observed equipment is not the defined one; empty when it is."""
    if not contract.get("motionContext"):
        return []
    if any(key not in seen for key in FIELDS):
        return ["equipment could not be observed"]
    kind, names, single, floor = _requirements(contract)
    held, dumbbells = seen["held"], seen["dumbbells"]
    empty, both = seen["emptyHandsSeen"], seen["handsSeen"] == 2
    shared, clear = seen["sharedWeight"], both and not seen["sideView"]  # profiles merge two hands into one
    same = shared and clear
    shown = f"seen: {held}, {dumbbells} dumbbell(s), {empty} of {seen['handsSeen']} visible hand(s) empty"
    rings = any("ring" in name for name in names)
    wrong = []
    if kind == "DUMBBELLS":
        if held != "dumbbell" or empty or (same and dumbbells < 2):  # two seen weights are not one
            wrong.append(f"needs a dumbbell in each hand; {shown}" + (", one shared weight" if same else ""))
    elif kind == "DUMBBELL":
        if held != "dumbbell" or (dumbbells > 1 and not empty and not shared):
            wrong.append(f"needs exactly one dumbbell; {shown}")
    elif kind == "BARBELL":
        if held != "barbell" or empty:
            wrong.append(f"needs a barbell; {shown}")
    elif "CABLE" in kind:
        if held != "cable_handle" or (single and clear and not shared):
            wrong.append(f"needs a cable{' with one handle in both hands' if single else ''}; {shown}")
    elif rings and held != "rings_or_straps":
        wrong.append(f"needs rings; {shown}")
    elif not rings and held != "nothing" and not empty:
        wrong.append(f"needs empty hands; {shown}")
    bench = any("bench" in name or "box" in name for name in names)
    if bench and not seen["benchUsed"]:
        wrong.append("needs a bench or box; none is used")
    if floor and not bench and seen["benchUsed"]:
        wrong.append("is done on the floor; a bench or box is used")
    definition = contract["motionContext"].get("exerciseDefinition") or {}
    if definition.get("armPath") == "out_to_sides" and seen["sideView"]:
        wrong.append("the arms open sideways, which a side view cannot show")
    if any("rack" in name for name in names) and not seen["rackSeen"]:
        wrong.append("needs a squat rack; none is visible")
    return wrong
