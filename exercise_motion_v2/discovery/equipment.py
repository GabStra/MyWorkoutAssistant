"""Hard equipment gate: the model counts what it sees, code compares it with the approved definition.

The model reports only the shape held; whether a bar is mounted or lifted is measured from the 2D track
(``movement.grip_still``). A video with other implements (kind or number), without the defined bench, rack, cable or rings, or resting on a
bench the definition does not have is rejected, whether it was found by search or supplied by the user. A hand the frames never show is not a mismatch.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from typing import Mapping, Sequence

from PIL import Image

from exercise_motion_v2.discovery.reply import extract_json
from exercise_motion_v2.resources import carried

HELD = ("nothing", "dumbbell", "kettlebell", "bar", "cable_handle", "rings_or_straps", "ab_wheel", "other")
# Shapes that load nothing when mounted: a bike's handlebar is also read as a cable handle.
GRIPS = ("bar", "cable_handle", "other")
COUNTS = ("dumbbells", "handsSeen", "emptyHandsSeen")
FLAGS = ("sideView", "frontView", "sharedWeight", "benchUsed", "rackSeen")
FIELDS = {"held": {"enum": list(HELD)}, "dumbbells": {"type": "integer", "minimum": 0, "maximum": 4},
          **{key: {"type": "integer", "minimum": 0, "maximum": 2} for key in ("handsSeen", "emptyHandsSeen")},
          **{flag: {"type": "boolean"} for flag in FLAGS}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": list(FIELDS), "properties": FIELDS}
# Asked alone, never naming the exercise or what it needs: told that two dumbbells were required, the model
# reported a second one in an empty hand. It counts only hands it sees: in a side view the far hand hides
# behind the near one, and "how many hands are empty" then came back as 1.
ASK = ("Count only what is visible in the picture. sideView: the person is seen from the side, so one side "
       "of the body largely covers the other. held: the shape of what the person's hands hold — choose 'nothing' "
       "if hands are empty; 'dumbbell' for a short handle with weights on both ends (not a bar); 'bar' for a long "
       "bar, pull-up bar, handlebar or rail, lifted or mounted; 'rings_or_straps' for gymnastic rings or straps "
       "hanging from above; 'ab_wheel' for a small wheel or roller gripped by handles on the floor; 'kettlebell' "
       "for a ball-shaped weight with a handle; 'cable_handle' ONLY when a visible cable or wire connects the "
       "grip to a pulley machine or weight stack. dumbbells: how many "
       "separate dumbbells are there in the person's hands. A dumbbell has a weight at each end; one that both "
       "hands hold together counts once. handsSeen: how many of the person's hands can you actually "
       "see. emptyHandsSeen: how many of those hold nothing. sharedWeight: true only if both "
       "hands grip the very same physical object; false when each hand has its own, even if they look identical. "
       "benchUsed: the person sits, lies, leans or rests a foot on a bench or box. rackSeen: a squat rack or "
       "stand is visible. frontView: the person's chest or back faces the camera squarely, so their left and right "
       "sides appear about equally, one on each side of the picture. It is false for a side view and for a "
       "diagonal view.")
LOOKS = 4  # frames asked one at a time: several in one request were answered worse
TIMEOUT_S = 180.0
BLANK_LEVEL = 40  # of 255: a fade or title gap with no pixel brighter than this (to 1%) shows nothing


def _blank(frame: bytes) -> bool:
    """A black frame: asked about one, the model still names implements (two dumbbells, seen on a real video)."""
    try:
        histogram = Image.open(BytesIO(frame)).convert("L").histogram()
    except OSError:
        return False  # not a picture this can judge
    return sum(histogram[BLANK_LEVEL:]) < 0.01 * sum(histogram)


def observe(client, frames: Sequence[bytes]) -> dict:
    """What ``LOOKS`` spread frames show, each judged alone; the middle or most common answer wins."""
    looker = client.shaped(SCHEMA) if hasattr(client, "shaped") else client
    frames = [frame for frame in frames if not _blank(frame)]
    picks = sorted({round(i * (len(frames) - 1) / (LOOKS - 1)) for i in range(LOOKS)}) if frames else []
    with ThreadPoolExecutor(LOOKS) as pool:  # one frame per request still, sent together
        replies = list(pool.map(carried(lambda i: extract_json(looker.ask(ASK, [frames[i]], TIMEOUT_S))), picks))
    replies = [r for r in replies if isinstance(r, dict) and all(key in r for key in FIELDS)]
    if not replies:
        return {}
    seen = {}
    for key in FIELDS:
        values = [r[key] for r in replies]
        if key in COUNTS:
            seen[key] = int(sorted(values)[len(values) // 2])
        elif key == "benchUsed":  # half the looks is enough: a bench seen from the front is easy to miss
            seen[key] = 2 * sum(map(bool, values)) >= len(values)
        elif key == "held":
            # Avoid silently breaking 2-2 ties toward cable_handle/other when frames disagree.
            seen[key] = max(set(values), key=lambda v: (values.count(v), v not in ("cable_handle", "other"), v == "nothing"))
        else:
            seen[key] = max(values, key=values.count)
    return seen


MOTION_VIEWS = ("side", "front", "either")  # the camera that shows a definition's movement


def motion_view(contract: Mapping | None) -> str:
    """The definition's ``motionView``; 'either' (no restriction) until it has been filled."""
    from exercise_motion_v2.discovery.definition import normalize_motion_view
    context = (contract or {}).get("motionContext") or {}
    view = (context.get("exerciseDefinition") or {}).get("motionView") or (contract or {}).get("motionView")
    return normalize_motion_view(view, contract) if view in MOTION_VIEWS else "either"


# Accessory names, contact targets and postures that already give the body something besides the floor to rest on.
SUPPORT_NAMES = ("bench", "box", "step", "platform", "chair", "seat", "ball")
SUPPORT_TARGETS = ("bench_or_box", "ball")
# Bar positions where the trunk carries the bar all set: a rack only holds it before and after.
TRUNK_BAR = ("upper_back", "front_rack")


def _requirements(contract: Mapping) -> tuple[str, list[str], bool, bool]:
    """(primary kind, accessory names, single cable handle, the definition has a raised support)."""
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition") or {}
    kind = str((context.get("primaryEquipment") or {}).get("type") or "").upper()
    names = [str(a.get("name") or "").lower() for a in context.get("requiredAccessories") or []]
    supported = ("MACHINE" in kind  # a machine brings its own seat or pad
                 or any(word in name for name in names for word in SUPPORT_NAMES)
                 or any(c.get("on") in SUPPORT_TARGETS for c in definition.get("contacts") or [])
                 or any((contract.get(pose) or {}).get("supportMode") == "seated"
                        for pose in ("startPoseConstraints", "endPoseConstraints")))
    return kind, names, definition.get("cableHandle") == "single", supported


def mismatch(contract: Mapping, seen: Mapping, still: bool | None = None) -> list[str]:
    """Why the observed equipment is not the defined one; empty when it is.

    ``still``: the hands stay put while the body moves, so what they grip is mounted and loads nothing; False, a
    held bar is lifted; None, not measured (no track yet, or nothing moves) and a bar may be either.
    """
    if not contract.get("motionContext"):
        return []
    if any(key not in seen for key in FIELDS):
        return ["equipment could not be observed"]
    kind, names, single, supported = _requirements(contract)
    held, dumbbells = seen["held"], seen["dumbbells"]
    empty, both = seen["emptyHandsSeen"], seen["handsSeen"] == 2
    shared, clear = seen["sharedWeight"], both and not seen["sideView"]  # profiles merge two hands into one
    same = shared and clear
    bar = held == "bar"
    grip = {True: " (hands stay still)", False: " (hands move)", None: ""}[still] if held in GRIPS else ""
    definition = contract["motionContext"].get("exerciseDefinition") or {}
    contacts = definition.get("contacts") or []
    ex_label = f"{contract.get('exerciseName') or ''} {contract.get('exerciseKey') or ''}".lower()
    mounted_bar = (any(c.get("part") == "hand" and c.get("on") == "bar" for c in contacts)
                   or any(w in ex_label for w in ("pull-up", "pull up", "chin-up", "chin up", "muscle-up", "dead hang"))
                   or any((contract.get(p) or {}).get("supportMode") == "hanging"
                          for p in ("startPoseConstraints", "endPoseConstraints")))
    unloaded = (held == "nothing"
                or (still is True and held in GRIPS)
                or (still is None and bar)
                or (mounted_bar and bar))
    shown = f"seen: {held}{grip}, {dumbbells} dumbbell(s), {empty} of {seen['handsSeen']} visible hand(s) empty"
    rings = any("ring" in name for name in names)
    ab_wheel = any(w in name for name in names for w in ("ab wheel", "core roller", "ab_wheel"))
    wrong = []
    if kind == "DUMBBELLS":
        # Lower-body passive-ballast exercises (calf raise, lunge, step-up, squat) may validly use 1 shared dumbbell.
        ballast = any(t in ex_label for t in ("calf raise", "lunge", "step-up", "step up", "split squat", "squat"))
        if ballast:
            if held != "dumbbell" or dumbbells < 1:
                wrong.append(f"needs a dumbbell in each hand; {shown}")
        elif held != "dumbbell" or empty or (same and dumbbells < 2):  # two seen weights are not one
            wrong.append(f"needs a dumbbell in each hand; {shown}" + (", one shared weight" if same else ""))
    elif kind == "DUMBBELL":
        if held != "dumbbell" or (dumbbells > 1 and not empty and not shared):
            wrong.append(f"needs exactly one dumbbell; {shown}")
    elif kind == "BARBELL":
        if not bar or still is True or empty:
            wrong.append(f"needs a barbell; {shown}")
    elif "CABLE" in kind:
        if held != "cable_handle" or (empty and empty == seen["handsSeen"]) or (single and clear and not shared):
            wrong.append(f"needs a cable{' with one handle in both hands' if single else ''}; {shown}")
    elif rings and held != "rings_or_straps":
        wrong.append(f"needs rings; {shown}")
    elif ab_wheel:
        if held == "nothing" or (empty and empty == seen["handsSeen"]):
            wrong.append(f"needs an ab wheel held in the hands; {shown}")
    elif not rings and not unloaded and not empty:  # a mounted grip is no load
        wrong.append(f"needs empty hands; {shown}")
    bench = any("bench" in name or "box" in name for name in names)
    if bench and not seen["benchUsed"]:
        wrong.append("needs a bench or box; none is used")
    # Only reject an undeclared bench when the body's trunk support is seated/lying (nothing would be drawn under it).
    # For standing, hanging, kneeling, or horizontal-floor exercises, a visible bench/box is often incidental
    # (step-up box, ankle pad, forearm rest, or foot elevation) and does not invalidate the movement.
    poses = (contract.get("startPoseConstraints") or {}, contract.get("endPoseConstraints") or {})
    trunk_needs_surface = any(p.get("supportMode") in ("seated", "lying") for p in poses) or not any(
        p.get("supportMode") for p in poses
    )
    if seen["benchUsed"] and not supported and trunk_needs_surface:
        wrong.append("has no bench or box; one is used")
    view = motion_view(contract)
    if view == "front" and seen["sideView"]:
        wrong.append("the movement goes sideways, which a side view cannot show")
    if view == "side" and seen["frontView"] and not seen["sideView"]:  # a diagonal view still shows it
        wrong.append("the movement goes forward and back, which a front view cannot show")
    # A bar the arms carry may rest on the rack between repetitions (a rack pull), so that rack stays required.
    definition = contract["motionContext"].get("exerciseDefinition") or {}
    unused_rack = kind == "BARBELL" and definition.get("barPosition") in TRUNK_BAR
    if any("rack" in name for name in names) and not unused_rack and not seen["rackSeen"]:
        wrong.append("needs a squat rack; none is visible")
    return wrong
