"""Vision-model review of the chosen source window and of the final rendered motion. Fails closed.

For the source the model answers fixed yes/no criteria. For the output it only reads single pictures into
fixed choices, without being told the exercise, and code compares the person with the render: asked to
judge both at once it passes a frozen figure, backward knees and a different exercise. Code owns the
question set, the verdict, the retry bound and the identity: a stored verdict is valid only for the exact
bytes that were reviewed. The caller
renders the views (``render.capture``), so this module imports no stage package except discovery's edge.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import math
import subprocess
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Sequence

import numpy as np

from ..contracts import PERSON_JUMP_TORSOS
from ..discovery import edge
from ..discovery.llama_server import LlamaCppClient
from ..discovery.model import ClientError, ModelClient, Window
from ..discovery.reply import extract_json
from ..track2d import clean, torso_segment

PROMPT_VERSION = 2
PERSON_WIDTH = 1280  # at 640 a distant person's hand height is misread
ATTEMPTS = 3
TIMEOUT_S = 180.0
REASON_LIMIT = 240

SOURCE_CRITERIA = {
    "sameExercise": "The person performs the named exercise as defined.",
    "singleSubject": "The same one person performs it in every frame.",
    "bodyVisible": "The moving limbs and the trunk stay visible.",
    "completeRepetition": "The frames contain a full repetition that returns to its start.",
    "equipmentMatches": "The equipment and support match the definition.",
}
# A hold has no repetition: asking for one made the model reject clips it described as correct.
HOLD_WORDING = {"completeRepetition": "The defined position is held still in every frame; no repetition is expected."}
OUTPUT_CRITERIA = {
    "exerciseRecognizable": "The rendered figure is recognisably doing the named exercise.",
    "matchesSource": "Limb positions, direction and range of movement follow the source frames.",
    "anatomyPlausible": "No joint bends impossibly and no body part is detached or twisted.",
    "equipmentPlacement": "Equipment is held or rested on correctly and does not pass through the body.",
    "supportContact": "Feet and body rest on the floor or bench without floating or sinking.",
}


@dataclass(frozen=True)
class Review:
    stage: str
    subject: str                    # sha256 of everything the model was shown, plus the question
    status: str                     # "reviewed" | "unavailable"
    criteria: dict[str, bool]
    reason: str
    attempts: int

    @property
    def passed(self) -> bool:
        return self.status == "reviewed" and bool(self.criteria) and all(self.criteria.values())


YES_NO = ("no", "yes")
READING = {
    "handsAboveShoulders": YES_NO, "handsBelowHips": YES_NO,
    "handsPosition": ("beside_body", "in_front", "out_to_the_sides", "behind_body", "overhead"),
    "knees": ("straight", "slightly_bent", "strongly_bent", "bent_backwards"),
    "trunk": ("upright", "leaning_forward", "horizontal", "reclined", "lying"),
    "equipment": ("none", "dumbbells", "barbell", "cable_or_rings", "other"),
}
READ_PROMPT = ("Look only at this picture of {}. Report exactly what is visible. Are the hands higher than the "
               "shoulders? Are the hands lower than the hips (at thigh level or below)? Where are the hands relative "
               "to the body, how are the knees, how is the trunk, and what do the hands hold (one dumbbell in each "
               "hand is dumbbells even when they touch; a barbell is one long bar both hands grip)? Do not guess the "
               "exercise.")
PERSON = "a person exercising"
# The mannequin has no face, so its facing must be stated: unstated, the model reads hands in front of it as behind.
# The review renderer puts the figure's forward axis towards the viewer in front views and to the right in side views.
FIGURE = ("one faceless 3D mannequin shown twice: in the left half it faces you, in the right half it is seen in "
          "profile facing to the right, so its chest and toes point right")
# Disagreements a single-frame reading produces on correct renders; beyond these the render differs.
HEIGHT_AGREEMENT = 0.6      # share of hand-height answers equal at the same phase
POSITION_AGREEMENT = 0.6    # share of phases whose hands are on the same side of the body
TRUNK_AGREEMENT = 0.6
BACKWARD_KNEES = 2          # phases reading a backward knee the person does not show
# Elbows and knees are measured, not asked: the model reads bent and straight elbows alike.
ANGLES = {f"{side}_{joint}": tuple(f"{side}_{n}" for n in chain) for side in ("left", "right")
          for joint, chain in (("elbow", ("shoulder", "elbow", "wrist")), ("knee", ("hip", "knee", "ankle")))}
ANGLE_LIMIT_DEG = 40.0      # mean |image angle - figure angle|; correct renders measure 2-18
ANGLE_CONFIDENCE = 0.5


def _angle(a, b, c) -> float:
    u, v = [x - y for x, y in zip(a, b)], [x - y for x, y in zip(c, b)]
    cosine = sum(x * y for x, y in zip(u, v)) / (math.dist(a, b) * math.dist(c, b) or 1.0)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def joint_mismatches(rows: Sequence[dict], times: Sequence[float], pose: dict) -> tuple[list[str], int]:
    """(elbows and knees whose figure angle disagrees with the detector's, joints that could be measured)."""
    width, height = pose["imageWidth"], pose["imageHeight"]
    exposures = pose["frames"]
    bad, measured = [], 0
    for name, chain in ANGLES.items():
        differences = []
        for row, time_s in zip(rows, times):
            seen = min(exposures, key=lambda e: abs(e["sourceTimeSec"] - time_s))
            if all(seen.get("jointConfidence", {}).get(j, 0.0) > ANGLE_CONFIDENCE for j in chain):
                image = [(seen["joints"][j][0] * width, seen["joints"][j][1] * height) for j in chain]
                differences.append(abs(_angle(*image) - _angle(*(row["joints"][j] for j in chain))))
        if len(differences) < 0.5 * len(rows):
            continue
        measured += 1
        mean = sum(differences) / len(differences)
        if mean > ANGLE_LIMIT_DEG:
            bad.append(f"{name} differs by {mean:.0f} degrees")
    return bad, measured


def hand_position(joints: dict) -> str:
    """Where the hands are in the body's own axes. Measured, not asked: depth is unreadable on the faceless figure."""
    def point(*names):
        return [sum(joints[n][axis] for n in names) / len(names) for axis in range(3)]

    def along(vector, axis):
        return sum(a * b for a, b in zip(vector, axis)) / (math.hypot(*axis) or 1.0)

    shoulders, hips = point("left_shoulder", "right_shoulder"), point("left_hip", "right_hip")
    up = [a - b for a, b in zip(shoulders, hips)]
    lateral = [a - b for a, b in zip(joints["left_shoulder"], joints["right_shoulder"])]
    forward = [lateral[1] * up[2] - lateral[2] * up[1], lateral[2] * up[0] - lateral[0] * up[2],
               lateral[0] * up[1] - lateral[1] * up[0]]
    torso, half_width = math.hypot(*up), math.hypot(*lateral) / 2
    hands = [[a - b for a, b in zip(joints[n], shoulders)] for n in ("left_wrist", "right_wrist")]
    outward = sum(abs(along(h, lateral)) for h in hands) / 2 - half_width
    above, ahead = (sum(along(h, axis) for h in hands) / 2 for axis in (up, forward))
    # The dominant direction names the position: a wide press grip reaches sideways and up, yet is in front.
    if outward > 0.5 * torso and outward > max(abs(ahead), above):
        return "out_to_the_sides"
    if above > 0.35 * torso and above > ahead:
        return "overhead"
    # Level with the shoulders and behind them (a bar on the back), hands can only be behind the body.
    behind = ahead < -0.25 * torso or (ahead < -0.1 * torso and abs(above) < 0.15 * torso)
    return "behind_body" if behind else "in_front"


SAME_HEIGHT = 0.3           # torso lengths: hand heights closer than this agree, whichever side of a line


def _hand_margins(joints: dict, up: float) -> tuple[float, float]:
    """(how far above the shoulders, how far below the hips) the hands are, in torso lengths.

    ``up`` is the sign of the height axis: +1 for world coordinates, -1 for image rows.
    """
    def mean(part):
        return [(a + b) / 2 for a, b in zip(joints["left_" + part], joints["right_" + part])]

    wrists, shoulders, hips = mean("wrist"), mean("shoulder"), mean("hip")
    torso = math.hypot(*(a - b for a, b in zip(shoulders, hips))) or 1.0
    return up * (wrists[1] - shoulders[1]) / torso, up * (hips[1] - wrists[1]) / torso


def hand_heights(pose: dict, time_s: float, figure: dict) -> tuple[dict[str, str], dict[str, str]]:
    """Measured (person, figure) answers about hand height; empty when the detector did not see the hands.

    Asked picture by picture, hands level with the shoulders read as above them or not by chance, so a
    bar carried on the back looked like hands that move on the person and not on the figure.
    """
    seen = min(pose["frames"], key=lambda e: abs(e["sourceTimeSec"] - time_s))
    wanted = [f"{side}_{part}" for side in ("left", "right") for part in ("wrist", "shoulder", "hip")]
    if not all(seen.get("jointConfidence", {}).get(j, 0.0) > ANGLE_CONFIDENCE for j in wanted):
        return {}, {}
    size = (pose["imageWidth"], pose["imageHeight"])
    person = _hand_margins({j: [seen["joints"][j][0] * size[0], seen["joints"][j][1] * size[1]] for j in wanted}, -1)
    drawn = _hand_margins(figure, 1)
    ours, theirs = {}, {}
    for key, mine, shown in zip(("handsAboveShoulders", "handsBelowHips"), person, drawn):
        theirs[key] = "yes" if shown > 0 else "no"
        ours[key] = theirs[key] if abs(mine - shown) <= SAME_HEIGHT else "yes" if mine > 0 else "no"
    return ours, theirs


HELD_READING = {"BARBELL": "barbell", "DUMBBELL": "dumbbells", "CABLE": "cable_or_rings", "RINGS": "cable_or_rings"}


def figure_facts(payload: dict, frame: int) -> dict[str, str]:
    """What the renderer is known to draw, replacing the model's reading of the faceless figure."""
    facts = {"handsPosition": hand_position(payload["frames"][frame]["joints"])}
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    held = {HELD_READING[o["kind"]] for o in scene.get("objects", []) if o.get("kind") in HELD_READING}
    if len(held) == 1:
        facts["equipment"] = held.pop()
    return facts


def reading_schema() -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(READING),
            "properties": {key: {"type": "string", "enum": list(values)} for key, values in READING.items()}}


def parse_reading(text: str) -> dict[str, str] | None:
    data = extract_json(text)
    if not isinstance(data, dict) or any(data.get(key) not in values for key, values in READING.items()):
        return None
    return {key: data[key] for key in READING}


def _side(position: str) -> str:
    return "front" if position in ("beside_body", "in_front") else position


def compare(person: Sequence[dict], figure: Sequence[dict], joints: Sequence[str] = ()) -> tuple[dict[str, bool], str]:
    """Output criteria from paired readings at the same phases plus measured elbow/knee disagreements."""
    count = len(person)
    notes = list(joints)

    def level(row):
        return 2 if row["handsAboveShoulders"] == "yes" else 0 if row["handsBelowHips"] == "yes" else 1

    height = sum(p[k] == f[k] for p, f in zip(person, figure)
                 for k in ("handsAboveShoulders", "handsBelowHips")) / (2 * count)
    frozen = len({level(r) for r in person}) > 1 and len({level(r) for r in figure}) == 1
    position = sum(_side(p["handsPosition"]) == _side(f["handsPosition"]) for p, f in zip(person, figure)) / count
    trunk = sum((p["trunk"] in ("horizontal", "lying")) == (f["trunk"] in ("horizontal", "lying"))
                for p, f in zip(person, figure)) / count
    backward = sum(f["knees"] == "bent_backwards" != p["knees"] for p, f in zip(person, figure))
    held = [max(sorted({r["equipment"] for r in rows}), key=[r["equipment"] for r in rows].count)
            for rows in (person, figure)]
    if height < HEIGHT_AGREEMENT:
        notes.append(f"hand height agrees in only {height:.0%} of answers")
    if frozen:
        notes.append("figure's hands do not move while the person's do")
    if position < POSITION_AGREEMENT:
        notes.append(f"hands on the same side in only {position:.0%} of phases")
    if held[0] != held[1]:
        notes.append(f"holds {held[1]}, person holds {held[0]}")
    if backward >= BACKWARD_KNEES:
        notes.append("knees bend backwards")
    if trunk < TRUNK_AGREEMENT:
        notes.append("trunk orientation differs")
    return ({"exerciseRecognizable": position >= POSITION_AGREEMENT and held[0] == held[1],
             "matchesSource": height >= HEIGHT_AGREEMENT and not frozen and not joints,
             "anatomyPlausible": backward < BACKWARD_KNEES, "equipmentPlacement": held[0] == held[1],
             "supportContact": trunk >= TRUNK_AGREEMENT}, "; ".join(notes))


def _criteria(stage: str) -> dict[str, str]:
    return {"source": SOURCE_CRITERIA, "output": OUTPUT_CRITERIA}[stage]


def schema(stage: str) -> dict:
    keys = list(_criteria(stage))
    return {"type": "object", "additionalProperties": False, "required": [*keys, "reason"],
            "properties": {**{k: {"type": "boolean"} for k in keys},
                           "reason": {"type": "string", "maxLength": REASON_LIMIT}}}


def vision_client(stage: str, base_url: str = "http://127.0.0.1:8090") -> LlamaCppClient:
    """A client constrained to one stage's verdict schema."""
    return LlamaCppClient(reading_schema() if stage == "output" else schema(stage), base_url)


def parse_verdict(stage: str, text: str) -> tuple[dict[str, bool], str] | None:
    """Every criterion present as a real boolean, else no verdict (never a default)."""
    data = extract_json(text)
    if not isinstance(data, dict) or not all(isinstance(data.get(k), bool) for k in _criteria(stage)):
        return None
    reason = " ".join(str(data.get("reason", "")).split())[:REASON_LIMIT]
    return {k: data[k] for k in _criteria(stage)}, reason


def subject_digest(stage: str, question: str, images: Sequence[bytes], identity: Sequence[str]) -> str:
    h = hashlib.sha256(json.dumps([PROMPT_VERSION, stage, question, list(identity)]).encode())
    for image in images:
        h.update(hashlib.sha256(image).digest())
    return h.hexdigest()


def _ask(stage: str, question: str, images: Sequence[bytes], identity: Sequence[str],
         client: ModelClient, wording: dict | None = None) -> Review:
    subject = subject_digest(stage, question, images, identity)
    if not images:
        return Review(stage, subject, "unavailable", {}, "no images to review", 0)
    lines = "\n".join(f"- {key}: {text}" for key, text in {**_criteria(stage), **(wording or {})}.items())
    prompt = f"{question}\nAnswer each with true only if clearly satisfied:\n{lines}\nReply as JSON with a short reason."
    failure = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            verdict = parse_verdict(stage, client.ask(prompt, images, TIMEOUT_S))
        except ClientError as exc:
            failure = str(exc)
            continue
        if verdict is not None:
            return Review(stage, subject, "reviewed", verdict[0], verdict[1], attempt)
        failure = "reply lacked a boolean for every criterion"
    return Review(stage, subject, "unavailable", {}, failure[:REASON_LIMIT], ATTEMPTS)


def _definition_text(contract: dict) -> str:
    context = contract.get("motionContext", {})
    definition = context.get("exerciseDefinition", {})
    equipment = [e.get("name") or e.get("type") for e in
                 [context.get("primaryEquipment"), *context.get("requiredAccessories", [])] if e]
    return (f"Exercise: {contract.get('exerciseName', 'unknown')}. "
            f"Movement: {definition.get('definingAction', contract.get('definingAction', ''))}. "
            f"Equipment: {', '.join(map(str, equipment)) or 'none'}.")


def person_switches(pose_receipt: Path) -> int:
    """Count torso-centre jumps in a detector receipt: a deterministic check that one subject was followed."""
    record = json.loads(Path(pose_receipt).read_text())["pose"]
    aspect = record["imageWidth"] / record["imageHeight"]
    previous, switches = None, 0
    for frame in clean(record["frames"], aspect):
        seen = torso_segment(frame["joints"], aspect)
        if not seen:
            continue
        centre, torso = seen
        if previous is not None and np.linalg.norm(centre - previous[0]) > PERSON_JUMP_TORSOS * previous[1]:
            switches += 1
        previous = (centre, torso)
    return switches


def review_source(video: Path, window: Window, contract: dict, client: ModelClient,
                  pose_receipt: Path | None = None, measured: bool = False) -> Review:
    """``measured``: the 2D track showed a closing full-range repetition, which then decides completeness
    instead of the model (its verdict on that one criterion proved unreliable)."""
    video = Path(video)
    identity = [hashlib.sha256(video.read_bytes()).hexdigest(), f"{window.start_s}:{window.end_s}"]
    switches = person_switches(pose_receipt) if pose_receipt else 0
    if switches:
        subject = subject_digest("source", "person-switch", [], identity)
        criteria = {key: key != "singleSubject" for key in SOURCE_CRITERIA}
        return Review("source", subject, "reviewed", criteria, f"tracked person jumped {switches} times", 0)
    try:
        frames = edge.review_frames(video, window)
    except ClientError as exc:
        return Review("source", subject_digest("source", "", [], identity), "unavailable", {}, str(exc)[:REASON_LIMIT], 0)
    question = f"These are frames in time order from one video clip. {_definition_text(contract)}"
    wording = None
    if contract.get("completionMode") == "stable_hold":
        question, wording = question + " This is a static hold, not a repetition.", HOLD_WORDING
    review = _ask("source", question, frames, identity, client, wording)
    if measured and review.status == "reviewed" and review.criteria:
        review = replace(review, criteria={**review.criteria, "completeRepetition": True},
                         reason=f"completeRepetition measured from the 2D track. {review.reason}")
    return review


def whole_window(video: Path) -> Window:
    """The full duration of an already cut clip."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(video)], capture_output=True, text=True, timeout=30, check=True).stdout
        return Window(0.0, float(out))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ClientError(f"cannot read the duration of {video}: {exc}") from exc


def _paired(front: Path, side: Path) -> bytes:
    from PIL import Image
    images = []
    for path in (front, side):
        picture = Image.open(path).convert("RGBA")
        flat = Image.new("RGBA", picture.size, "white")
        flat.alpha_composite(picture)
        images.append(flat.convert("RGB"))
    sheet = Image.new("RGB", (images[0].width + images[1].width, images[0].height), "white")
    sheet.paste(images[0], (0, 0))
    sheet.paste(images[1], (images[0].width, 0))
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=92)
    return out.getvalue()


def _output_request(payload_path: Path, source_video: Path, window: Window, views: Sequence[Path],
                    contract: dict) -> tuple[str, list[bytes], list[str], list[str], list[str]]:
    """(question, person pictures then figure pictures, identity, joint mismatches) at the rendered key frames."""
    payload = json.loads(Path(payload_path).read_text())
    rows = payload["frames"]
    frames = len(rows)
    by_view: dict[str, dict[float, Path]] = {"front": {}, "side": {}, "top": {}}
    for path in map(Path, views):
        view, cursor = path.stem.rstrip("0123456789"), int(path.stem.lstrip("abcdefghijklmnopqrstuvwxyz"))
        if view in by_view and cursor / 1000 < frames:  # render.capture names the cursor in thousandths
            by_view[view][cursor / 1000] = path
    keys: list[float] = []
    for cursor in sorted(by_view["front"].keys() & by_view["side"].keys()):
        if not keys or cursor - keys[-1] >= 1:  # skip the half-frame wrap probes
            keys.append(cursor)
    pose_path = Path(source_video).with_name("detector_pose.json")  # written by generate beside its cut
    identity = [hashlib.sha256(Path(p).read_bytes()).hexdigest()
                for p in (payload_path, source_video, pose_path, *views)]
    question = f"{_definition_text(contract)} {READ_PROMPT} {PERSON}; {FIGURE}"
    if len(keys) < 3 or frames < 2:
        return question, [], identity, [], ([], [])
    # The moment each exported frame came from: a movement is often one repetition inside a longer clip.
    seconds = [float(row["sourceTimeSec"]) for row in rows]
    if min(seconds) < window.start_s - .1 or max(seconds) > window.end_s + .1:  # times count from the uncut parent
        seconds = [t - seconds[0] + window.start_s for t in seconds]
    if max(seconds) > window.end_s + .1:
        return question, [], identity, [], ([], [])
    times = [min(seconds[int(k)], window.end_s - .05) for k in keys]
    envelope = json.loads(pose_path.read_text())
    if envelope["sourceVideoSha256"] != identity[1]:
        raise ValueError("detector pose belongs to a different video")
    mismatches, measured = joint_mismatches(rows, seconds, envelope["pose"])
    if not measured:
        return question, [], identity, [], ([], [])
    person = edge.frames_at(Path(source_video), times, PERSON_WIDTH)
    figure = [_paired(by_view["front"][k], by_view["side"][k]) for k in keys]
    facts, measured_person = [], []
    for k, time_s in zip(keys, times):
        frame = min(int(k), frames - 1)
        ours, drawn = hand_heights(envelope["pose"], time_s, rows[frame]["joints"])
        facts.append({**figure_facts(payload, frame), **drawn})
        measured_person.append(ours)
    return question, [*person, *figure], identity, mismatches, (facts, measured_person)


def _asked(question: str, facts: Sequence[dict]) -> str:
    return " ".join([question, *(value for group in facts for known in group for value in known.values())])


def output_subject(payload_path: Path, source_video: Path, window: Window, views: Sequence[Path],
                   contract: dict) -> str:
    """The identity a stored output verdict must carry to still apply."""
    question, images, identity, _, facts = _output_request(payload_path, source_video, window, views, contract)
    return subject_digest("output", _asked(question, facts), images, identity)


def _read(client: ModelClient, image: bytes, what: str) -> tuple[dict | None, int, str]:
    failure = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            reading = parse_reading(client.ask(READ_PROMPT.format(what), [image], TIMEOUT_S))
        except ClientError as exc:
            failure = str(exc)
            continue
        if reading is not None:
            return reading, attempt, ""
        failure = "reply lacked a listed choice for every field"
    return None, ATTEMPTS, failure


def review_output(payload_path: Path, source_video: Path, window: Window, views: Sequence[Path],
                  contract: dict, client: ModelClient) -> Review:
    """``views`` are front/side/top renders of ``payload_path`` at phase cursors, produced by the caller."""
    try:
        question, images, identity, mismatches, facts = _output_request(payload_path, source_video, window, views, contract)
    except (ClientError, OSError, ValueError, KeyError) as exc:
        return Review("output", subject_digest("output", "", [], []), "unavailable", {}, str(exc)[:REASON_LIMIT], 0)
    subject = subject_digest("output", _asked(question, facts), images, identity)
    if not images:
        return Review("output", subject, "unavailable", {}, "no images to review", 0)
    phases = len(images) // 2
    whats = [PERSON] * phases + [FIGURE] * phases
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda item: _read(client, *item), zip(images, whats)))
    attempts = max(a[1] for a in answers)
    failure = next((a[2] for a in answers if a[0] is None), "")
    if failure:
        return Review("output", subject, "unavailable", {}, failure[:REASON_LIMIT], attempts)
    readings = [a[0] for a in answers]
    figure = [{**reading, **known} for reading, known in zip(readings[phases:], facts[0])]
    person = [{**reading, **known} for reading, known in zip(readings[:phases], facts[1])]
    criteria, reason = compare(person, figure, mismatches)
    return Review("output", subject, "reviewed", criteria, reason[:REASON_LIMIT], attempts)


def save_review(path: Path, review: Review) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({**asdict(review), "passed": review.passed}, indent=2), encoding="utf-8")
    temporary.replace(path)


def review_is_current(path: Path, review_subject: str) -> bool:
    """A stored verdict counts only when it passed and was made on exactly these inputs."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        criteria = record["criteria"]
        return (record["subject"] == review_subject and record["status"] == "reviewed"
                and set(criteria) == set(_criteria(record["stage"])) and all(v is True for v in criteria.values()))
    except (OSError, ValueError, KeyError, TypeError):
        return False
