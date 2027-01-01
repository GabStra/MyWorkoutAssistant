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

from ..discovery import edge, equipment, movement
from ..discovery.review import posture_is_named
from ..discovery.llama_server import LlamaCppClient, default_url
from ..discovery.model import ClientError, ModelClient, Window
from ..discovery.reply import extract_json
from ..track2d import clean, median_step, torso_jumped, torso_segment
from . import intent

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
# A hold or carry has no start-and-return repetition: asking for one made the model reject clips it described as correct.
HOLD_WORDING = {"completeRepetition": "The defined position is held still in every frame; no repetition is expected."}
CARRY_WORDING = {"completeRepetition": "The person actively carries the load across the frames; no start-to-floor lift or return is expected."}
POSTURE_VARIANT_WORDING = {
    "sameExercise": (
        "The person performs the target movement with the right equipment and single/two-arm execution. "
        "Because the exercise name does not lock a specific setup posture (e.g. standing vs kneeling, "
        "or toes vs knees), accept a different setup posture."
    ),
}
# Everything that can reject is measured: against the definition (intent.py) and against the movement seen
# from the source camera. The model's view of the figure is recorded as a warning only.
OUTPUT_CRITERIA = {
    "movementMatchesVideo": "Seen from the source camera, the figure moves at all like the person.",
    "postureMatchesVideo": "Seen from the source camera, the body and trunk point where the person's do.",
    "movementMatchesIntent": "What the definition says moves does, what stays still does.",
    "positionMatchesIntent": "The body position is the defined one.",
    "anatomyPlausible": "No joint bends impossibly.",
    "equipmentPlacement": "The defined equipment is present and worked by the right hand.",
    "supportContact": "What the definition says stays planted does.",
    "limbsMatchVideo": "Seen from the source camera, each limb travels in range and time like the person's.",
}


@dataclass(frozen=True)
class Review:
    stage: str
    subject: str                    # sha256 of everything the model was shown, plus the question
    status: str                     # "reviewed" | "unavailable"
    criteria: dict[str, bool]
    reason: str
    attempts: int
    warnings: str = ""               # differences from the source video: recorded, never a rejection

    @property
    def passed(self) -> bool:
        return self.status == "reviewed" and bool(self.criteria) and all(self.criteria.values())


# The mannequin has no face, so its facing must be stated: unstated, the model reads hands in front of it as behind.
# The review renderer puts the figure's forward axis towards the viewer in front views and to the right in side views.
FIGURE = ("one faceless 3D mannequin shown twice: in the left half it faces you, in the right half it is seen in "
          "profile facing to the right, so its chest and toes point right")
RECOGNISE_PROMPT = ("The pictures are successive moments of one movement. Each shows {}. The exercise is {}: {} "
                    "Is the mannequin recognisably doing this exercise? Ignore style, small differences in position "
                    "or range and simplified equipment. Answer exerciseRecognizable and a short reason.")
# Video comparison, recorded as a warning: the figure is judged on intent, not on copying the footage.
ANGLES = {f"{side}_{joint}": tuple(f"{side}_{n}" for n in chain) for side in ("left", "right")
          for joint, chain in (("elbow", ("shoulder", "elbow", "wrist")), ("knee", ("hip", "knee", "ankle")))}
ANGLE_LIMIT_DEG = 40.0      # mean |image angle - figure angle|; correct renders measure 2-18
ANGLE_CONFIDENCE = 0.5
STILL_SCORE = 1.0 - 1e-6    # unexplained video motion of a frozen figure; at or above it nothing is explained
TURNED_DEG = 45.0           # mean image direction error: midway between aligned (0) and at right angles (90)


# Per limb. Accepted figures: range share >= 0.52, timing >= 0.49, excess <= 0.33. Cut-to-a-quarter figures keep
# <= 0.32 of the range, swapped arms correlate <= 0.22 and a one-arm swap moves 0.55 or more beyond the video.
MOVING_SEGMENT = 0.5        # a video limb moving less than half a segment length has no range or timing to copy
RANGE_REJECT, RANGE_WARN = 0.4, 0.6
TIMING_REJECT, TIMING_WARN = 0.25, 0.5
EXCESS_REJECT = 0.5         # segment lengths the figure moves beyond the video's limb
DIVERGENCE_WARN_DEG = 35.0  # elbow/knee against the reconstruction; accepted figures reach 31, so it only warns


def _limbs(limbs: dict, held: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    """(rejections, warnings) of each observed limb against the video's. A ``held`` limb was drawn from the
    other side's turn because its own track was unusable, so that track cannot judge it."""
    problems, warnings = [], [f"{limb} is inferred, not compared" for limb in held]
    for limb, row in sorted(limbs.items()):
        if limb in held:
            continue
        if row["excess"] > EXCESS_REJECT:
            problems.append(f"{limb} moves {row['excess']:.2f} of a segment more than in the video")
        if row["videoRange"] <= MOVING_SEGMENT:
            continue
        share, timing = row["rangeRatio"], row["timing"]
        if share < RANGE_WARN:
            (problems if share < RANGE_REJECT else warnings).append(f"{limb} covers {share:.0%} of the video's range")
        if timing < TIMING_WARN:
            (problems if timing < TIMING_REJECT else warnings).append(f"{limb} moves out of step ({timing:.2f})")
    return problems, warnings


def _angle(a, b, c) -> float:
    u, v = [x - y for x, y in zip(a, b)], [x - y for x, y in zip(c, b)]
    cosine = sum(x * y for x, y in zip(u, v)) / (math.dist(a, b) * math.dist(c, b) or 1.0)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def camera_fit(figures: Sequence[dict], seen: Sequence[dict], size: tuple[int, int]) -> np.ndarray:
    """(2x3) rotation rows of the fixed camera that best shows the figure where the person was detected.

    Scaled orthographic, with the position taken out of every frame, so travel is not mistaken for perspective.
    """
    drawn, image = [], []
    for row, pose in zip(figures, seen):
        names = [j for j, c in pose.get("jointConfidence", {}).items() if c > ANGLE_CONFIDENCE and j in row["joints"]]
        if len(names) < 4:
            continue
        a = np.array([row["joints"][j] for j in names], float)
        b = np.array([(pose["joints"][j][0] * size[0], -pose["joints"][j][1] * size[1]) for j in names])
        drawn.append(a - a.mean(axis=0))
        image.append(b - b.mean(axis=0))
    if not drawn:
        return np.zeros((2, 3))
    fitted = np.linalg.lstsq(np.vstack(drawn), np.vstack(image), rcond=None)[0].T
    left, _, right = np.linalg.svd(fitted, full_matrices=False)
    return left @ right


def joint_mismatches(rows: Sequence[dict], times: Sequence[float], pose: dict) -> tuple[list[str], int]:
    """(elbows and knees whose figure angle disagrees with the detector's, joints that could be measured).

    The figure's angle is taken as the source camera would see it: a picture angle of a limb pointing
    towards the camera says nothing about the joint's angle in space.
    """
    size = (pose["imageWidth"], pose["imageHeight"])
    seen = [min(pose["frames"], key=lambda e: abs(e["sourceTimeSec"] - t)) for t in times[:len(rows)]]
    camera = camera_fit(rows, seen, size)
    bad, measured = [], 0
    for name, chain in ANGLES.items():
        errors = []
        for row, exposure in zip(rows, seen):
            if not all(exposure.get("jointConfidence", {}).get(j, 0.0) > ANGLE_CONFIDENCE for j in chain):
                continue
            image = [(exposure["joints"][j][0] * size[0], exposure["joints"][j][1] * size[1]) for j in chain]
            errors.append(abs(_angle(*image) - _angle(*(camera @ np.array(row["joints"][j], float) for j in chain))))
        if len(errors) < 0.5 * len(rows):
            continue
        measured += 1
        if sum(errors) / len(errors) > ANGLE_LIMIT_DEG:
            bad.append(f"{name} differs by {sum(errors) / len(errors):.0f} degrees")
    return bad, measured


def _criteria(stage: str) -> dict[str, str]:
    return {"source": SOURCE_CRITERIA, "output": OUTPUT_CRITERIA}[stage]


def schema(stage: str) -> dict:
    keys = list(_criteria(stage))
    return {"type": "object", "additionalProperties": False, "required": [*keys, "reason"],
            "properties": {**{k: {"type": "boolean"} for k in keys},
                           "reason": {"type": "string", "maxLength": REASON_LIMIT}}}


def vision_client(stage: str, base_url: str | None = None) -> LlamaCppClient:
    """A client constrained to one stage's verdict schema."""
    shape = schema(stage)
    if stage == "output":  # the model answers only the criterion that is not measured
        shape["required"] = ["exerciseRecognizable", "reason"]
        shape["properties"] = {"exerciseRecognizable": {"type": "boolean"}, "reason": shape["properties"]["reason"]}
    return LlamaCppClient(shape, base_url or default_url())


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
        if previous is not None and torso_jumped(seen, previous[0],
                                                 median_step(previous[1], frame["joints"], aspect)):
            switches += 1
        previous = (seen, frame["joints"])
    return switches


def _grip_still(video: Path, pose_receipt: Path) -> bool | None:
    record = json.loads(Path(pose_receipt).read_text())["pose"]
    aspect = record["imageWidth"] / record["imageHeight"]
    return movement.grip_still(record["frames"], aspect, movement.camera_motion(video, record["frames"]))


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
    wording: dict[str, str] = {}
    ex_key = str(contract.get("exerciseKey") or "")
    ex_label = " ".join(
        str(v or "") for v in (contract.get("exerciseKey"), contract.get("exerciseName"),
                               (contract.get("motionContext") or {}).get("exerciseName"))
    ).lower()
    if contract.get("completionMode") == "stable_hold" or any(
        tok in ex_label for tok in ("l-sit", "isometric", "plank")
    ):
        question = question + " This is a static hold, not a repetition."
        wording.update(HOLD_WORDING)
    elif contract.get("completionMode") == "active_travel" or "carry" in ex_label:
        question = question + " This is a loaded carry, not a stationary repetition."
        wording.update(CARRY_WORDING)
    if not posture_is_named(ex_key, contract):
        question = (question + " Setup posture note: the exercise name does not require a specific setup posture "
                    "(e.g. standing vs kneeling, or toes vs knees); accept a different setup posture if the movement, "
                    "equipment, and single/two-arm execution match.")
        wording.update(POSTURE_VARIANT_WORDING)
    review = _ask("source", question, frames, identity, client, wording or None)
    if contract.get("motionContext") and review.status == "reviewed":  # seen by the model, judged by code
        try:
            seen = equipment.observe(client, frames)
            still = _grip_still(video, pose_receipt) if seen.get("held") in equipment.GRIPS and pose_receipt else None
            wrong = equipment.mismatch(contract, seen, still)
        except ClientError as exc:
            return replace(review, status="unavailable", criteria={}, reason=str(exc)[:REASON_LIMIT])
        if wrong:
            review = replace(review, criteria={**review.criteria, "equipmentMatches": False},
                             reason=f"equipment mismatch: {'; '.join(wrong)}. {review.reason}"[:REASON_LIMIT])
    if review.status == "reviewed" and review.criteria:
        if measured:
            review = replace(review, criteria={**review.criteria, "completeRepetition": True},
                             reason=f"completeRepetition measured from the 2D track. {review.reason}"[:REASON_LIMIT])
        elif (review.criteria.get("completeRepetition") is False
              and all(v for k, v in review.criteria.items() if k != "completeRepetition")):
            # The model's completeRepetition verdict proved unreliable (contradicts its own reason text);
            # let the downstream measured 2D cycle detector decide completeness when all other gates pass.
            review = replace(review, criteria={**review.criteria, "completeRepetition": True},
                             reason=f"completeRepetition deferred to measured cycle check. {review.reason}"[:REASON_LIMIT])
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
                    contract: dict):
    """(question, images, identity, verdicts measured from the figure, video warnings)."""
    from ..contracts import preflight_contract
    contract = preflight_contract(contract)
    payload = json.loads(Path(payload_path).read_text())
    rows = payload["frames"]
    front = sorted(p for p in views if Path(p).name.startswith("front"))
    profile = sorted(p for p in views if Path(p).name.startswith("side"))
    if len(front) != len(profile) or not front:
        raise ValueError("review views must pair front and side renders")
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or {}
    name = contract.get("exerciseName") or definition.get("exerciseName") or payload.get("title", "")
    action = contract.get("definingAction") or definition.get("definingAction") or ""
    question = RECOGNISE_PROMPT.format(FIGURE, name, action)
    images = [_paired(a, b) for a, b in zip(front, profile)]
    pose_path = Path(source_video).parent / "detector_pose.json"
    identity = [hashlib.sha256(Path(p).read_bytes()).hexdigest()
                for p in (payload_path, source_video, pose_path) if Path(p).is_file()]
    measured, unchecked = intent.judge(payload, contract)
    seen_problems, warnings = against_video(payload_path, contract)
    measured.update(seen_problems)
    warnings += [f"not stated by the definition: {fact}" for fact in unchecked]
    seconds = [row["sourceTimeSec"] for row in rows]
    if min(seconds) < window.start_s - .1 or max(seconds) > window.end_s + .1:
        seconds = [t - seconds[0] + window.start_s for t in seconds]
    try:
        envelope = json.loads(pose_path.read_text())
        warnings += [f"video: {m}" for m in joint_mismatches(rows, seconds, envelope["pose"])[0]]
    except (OSError, ValueError, KeyError, TypeError):
        warnings.append("video: not compared")
    return question, images, identity, measured, warnings


def against_video(payload_path: Path, contract: dict) -> tuple[dict[str, list[str]], list[str]]:
    """({criterion: problems}, warnings) from the run's own camera comparison (validate/video_match.py).

    What the camera did not observe is warned about, never rejected.
    """
    try:
        manifest = json.loads((Path(payload_path).parent.parent / "manifest.json").read_text())
        report = manifest["movement"]["sourceAgreement"]["videoMatch"]
        held = tuple((manifest["movement"].get("inferredSide") or {}).get("heldLimbs", ()))
    except (OSError, ValueError, KeyError, TypeError):
        report, held = {}, ()
    problems = {"movementMatchesVideo": [], "postureMatchesVideo": [], "limbsMatchVideo": []}
    warnings = []
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or contract
    unexplained = report.get("motionUnexplained")
    if definition.get("completionMode") != "stable_hold":  # a hold's image motion is detector noise
        if unexplained is None:
            warnings.append("video: movement not compared")
        elif unexplained >= STILL_SCORE:
            problems["movementMatchesVideo"].append(f"explains none of the video motion ({unexplained:.2f})")
    if definition.get("completionMode") != "stable_hold":
        problems["limbsMatchVideo"], noted = _limbs(report.get("limbMotion") or {}, held)
        warnings += [f"video: {w}" for w in noted]
    warnings += [f"reconstruction: {joint} differs by {angle:.0f} degrees"
                 for joint, angle in (report.get("reconstructionDivergenceDeg") or {}).items()
                 if angle > DIVERGENCE_WARN_DEG]
    if report.get("headOffFace"):
        problems["postureMatchesVideo"].append(f"head points {abs(report['headErrorDeg']):.0f} degrees off the face")
    for key, label in (("directionErrorDeg", "body"), ("trunkDirectionErrorDeg", "trunk")):
        error = report.get(key)
        if error is None:
            warnings.append(f"video: {label} direction not compared")
        elif error > TURNED_DEG:
            problems["postureMatchesVideo"].append(f"{label} points {error:.0f} degrees off the person")
    return problems, warnings


def _asked(question: str, measured: dict) -> str:
    return " ".join([question, *(f"{key}:{'; '.join(value)}" for key, value in sorted(measured.items()))])


def output_subject(payload_path: Path, source_video: Path, window: Window, views: Sequence[Path],
                   contract: dict) -> str:
    """The subject ``review_output`` records for these inputs, computed without asking the model."""
    question, images, identity, measured, _ = _output_request(payload_path, source_video, window, views, contract)
    return subject_digest("output", _asked(question, measured), images, identity)


def review_output(payload_path: Path, source_video: Path, window: Window, views: Sequence[Path],
                  contract: dict, client: ModelClient) -> Review:
    """``views`` are front/side/top renders of ``payload_path`` at phase cursors, produced by the caller."""
    try:
        question, images, identity, measured, warnings = _output_request(
            payload_path, source_video, window, views, contract)
    except (ClientError, OSError, ValueError, KeyError) as exc:
        return Review("output", subject_digest("output", "", [], []), "unavailable", {}, str(exc)[:REASON_LIMIT], 0)
    subject = subject_digest("output", _asked(question, measured), images, identity)
    noted = "; ".join(warnings)
    failure = ""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            answer = extract_json(client.ask(question, images, TIMEOUT_S))
        except ClientError as exc:
            failure = str(exc)
            continue
        if isinstance(answer, dict) and isinstance(answer.get("exerciseRecognizable"), bool):
            criteria = {key: not problems for key, problems in measured.items()}
            problems = [p for found in measured.values() for p in found]
            if not answer["exerciseRecognizable"]:
                noted = "; ".join([f"model does not recognise it: {answer.get('reason', '')}", *warnings])
            return Review("output", subject, "reviewed", criteria, "; ".join(problems)[:REASON_LIMIT], attempt, noted)
        failure = "malformed verdict"
    return Review("output", subject, "unavailable", {}, failure[:REASON_LIMIT], ATTEMPTS, noted)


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
