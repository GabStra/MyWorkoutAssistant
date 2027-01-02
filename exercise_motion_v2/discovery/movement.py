"""What the person in the selected cut moves and how they stand, measured from its 2D track: a definition drafted
from text cannot know it. Completion mode is not measured: the track did not decide it reliably. Left/right
coordination is judged only where the track plainly contradicts a mirrored claim. A body pivoting about its knees
with its hips held straight is measured too: a drafted sentence may claim a hip bend there.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

from exercise_motion_v2.discovery.equipment import TRUNK_BAR
from exercise_motion_v2.track2d import clean, torso_segment

LIMBS = {"upper_limb": ("shoulder", "elbow", "wrist"), "lower_limb": ("hip", "knee", "ankle")}
# Degrees an angle must sweep for its region to count as moving. On the repetition windows of the 16 cached
# movements, still limbs and hips reach 33 and working ones start at 42. A torso rotating less (a ring row
# sweeps 26, a still split squat 33) cannot be told from a still one.
MOVES_DEG = 35.0
SEEN = 0.5            # keypoint confidence at which a joint counts as seen
SEEN_SHARE = 0.5      # share of frames a joint chain must be seen in to be measured
# Torso lengths a wrist travels against the trunk. Hands holding a bar on the trunk read up to 0.44 (front view,
# foreshortened); hands that carry it read 0.73 and more (bench press, row, overhead press).
HAND_TRAVEL_TORSOS = 0.6
# Posture claims (checked again on the fitted 3D by orchestrate/intent.py) are judged only where a 2D view decides
# them. Shoulder width in torso lengths is about 0.7 seen from the front and 0 from the side; up to FRONTAL_SHOULDERS
# a forward lean or knee bend still shows at two thirds or more of its size.
FRONTAL_SHOULDERS = 0.55
FRONT_SHOULDERS = 0.6        # from here the feet's sideways spread shows at nearly full size
UPRIGHT_DEG, TILTED_DEG, LYING_DEG = 20.0, 40.0, 70.0  # apparent torso lean (the 3D gate splits at 30)
# Projection keeps a straight leg straight, so a knee that looks bent is bent. The reverse needs the view above.
BENT_KNEE_DEG, STRAIGHT_KNEE_DEG = 140.0, 155.0
SEGMENT_TORSOS = 0.5         # a thigh or shank drawn shorter points at the camera and its angle means nothing
END_SHARE = 0.1              # share of the cut that shows its start (and its end) position
# Torso lengths a wrist travels in the scene. On the cached clips hands on a mounted bar (pull-up, bike) read up
# to 0.06 and hands that lift or carry one 0.28 and more.
STILL_HANDS_TORSOS = 0.15
BODY_OVER_HANDS = 3.0  # the body must travel this much farther: a small lift moves hands and body alike
CAMERA_WIDTH = 480     # pixels; enough to follow the background
# Two sides are out of step (pedalling, marching) when both knees or elbows bend by MOVES_DEG or more, one while the
# other straightens (correlation of their angles), and they differ by more than the output review lets a mirrored
# pair differ. On the cached clips pedalling reads -0.97; a symmetric row read in a side view reaches -0.73.
OUT_OF_STEP = -0.8
SIDES_APART_DEG = 20.0
MIRRORABLE = {"arms": "upper_limb", "legs": "lower_limb"}
# Knee to shoulder, shortest over longest, keeps its length only while the hips stay straight. The detector's hip
# point cannot say it (it rides on the buttocks and reads a straight body lying flat as bent by 46). On the cached
# clips a straight pivot reads 0.90 and hip hinges, crunches, squats and pedalling 0.37 to 0.68.
RIGID_LINE = 0.85
PIVOT_ACTION = ("Lower the body forward from the knees and return, keeping knees, hips and shoulders in one straight "
                "line; the hips do not bend.")


def _sweep(degrees: np.ndarray) -> float:
    turned = np.degrees(np.unwrap(np.radians(degrees)))
    return float(np.percentile(turned, 95) - np.percentile(turned, 5))


def _direction(vectors: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(vectors[:, 0], vectors[:, 1]))


def _bend(upper: np.ndarray, lower: np.ndarray) -> np.ndarray:
    """Degrees the middle joint is bent between a chain's two segments; 0 is straight."""
    return np.abs((_direction(lower) - _direction(upper) + 180.0) % 360.0 - 180.0)


def _seen(frames: Sequence[dict], aspect: float) -> list[tuple[dict, object]]:
    """``(confident joints, torso segment)`` of each cleaned frame that shows the torso."""
    return [(f["joints"], t) for f in _confident(frames, aspect) if (t := torso_segment(f["joints"], aspect))]


def _confident(frames: Sequence[dict], aspect: float) -> list[dict]:
    """The cleaned frames holding only confident joints, one for one."""
    return clean([{**f, "joints": {n: p for n, p in f["joints"].items()
                                    if f.get("jointConfidence", {}).get(n, 1.0) >= SEEN}} for f in frames], aspect)


def _mid(joints: dict, part: str, aspect: float) -> np.ndarray:
    ends = [joints[n][:2] for n in (f"left_{part}", f"right_{part}") if n in joints]
    return np.mean(ends, axis=0) * (aspect, 1.0)


def hand_travel(frames: Sequence[dict], aspect: float) -> float | None:
    """Torso lengths the farther-moving wrist travels from the shoulders, in the trunk's own frame, so neither a
    tipping trunk nor a moving body counts; ``None`` when neither wrist is seen enough."""
    seen = [joints for joints, _ in _seen(frames, aspect)]
    if len(seen) < 8:
        return None
    trunk = np.array([_mid(j, "shoulder", aspect) - _mid(j, "hip", aspect) for j in seen])
    length = np.linalg.norm(trunk, axis=1)
    along = trunk / np.maximum(length, 1e-9)[:, None]
    travels = []
    for name in ("left_wrist", "right_wrist"):
        at = [i for i, j in enumerate(seen) if name in j]
        if len(at) < max(8, SEEN_SHARE * len(seen)):
            continue
        offset = np.array([np.array(seen[i][name][:2]) * (aspect, 1.0) - _mid(seen[i], "shoulder", aspect) for i in at])
        u = along[at]
        local = np.stack([(offset * u).sum(1), offset[:, 1] * u[:, 0] - offset[:, 0] * u[:, 1]], 1)
        travels.append(float(np.linalg.norm(np.ptp(np.percentile(local, (5, 95), axis=0), axis=0))))
    return round(max(travels) / float(np.median(length)), 2) if travels else None


def camera_motion(video: Path, frames: Sequence[dict]) -> list[np.ndarray]:
    """Per frame, the 3x3 map from its normalized picture coordinates to the first frame's, followed on the
    background outside the person; a step that cannot be followed counts as no camera movement."""
    import cv2

    capture, maps, total, before = cv2.VideoCapture(str(video)), [], np.eye(3), None
    for frame in frames:
        ok, picture = capture.read()
        if not ok:
            break
        gray = cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY)
        scale = min(1.0, CAMERA_WIDTH / gray.shape[1])
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        size = np.array(gray.shape[::-1], float)
        background = np.full(gray.shape, 255, np.uint8)
        if frame["joints"]:
            points = np.array([p[:2] for p in frame["joints"].values()]) * size
            margin = 0.25 * (points.max(0) - points.min(0)) + 10
            low, high = np.maximum(points.min(0) - margin, 0).astype(int), (points.max(0) + margin).astype(int)
            background[low[1]:high[1], low[0]:high[0]] = 0
        if before is not None:
            corners = cv2.goodFeaturesToTrack(before[0], 300, 0.01, 8, mask=before[1])
            if corners is not None and len(corners) >= 10:
                moved, found, _ = cv2.calcOpticalFlowPyrLK(before[0], gray, corners, None)
                kept = (found.ravel() == 1) if found is not None else np.zeros(0, dtype=bool)
                if kept.sum() >= 10:
                    step, inliers = cv2.estimateAffinePartial2D(moved[kept], corners[kept],
                                                                method=cv2.RANSAC, ransacReprojThreshold=1.0)
                    if step is not None and inliers is not None and inliers.sum() >= 10:
                        normalize = np.diag([*(1 / size), 1.0])
                        total = total @ normalize @ np.vstack([step, [0, 0, 1]]) @ np.linalg.inv(normalize)
        maps.append(total)
        before = gray, background
    capture.release()
    return maps


def grip_still(frames: Sequence[dict], aspect: float, camera: Sequence[np.ndarray]) -> bool | None:
    """True when the hands stay put in the scene while the body moves (a mounted bar, rail or handlebar), False
    when they travel with a load; ``None`` when no wrist is seen enough or nothing moves. ``camera``: from
    ``camera_motion``, so a panning or zooming camera moves neither."""
    seen = [(f["joints"], to_first) for f, to_first in zip(_confident(frames, aspect), camera)]
    torsos = [t[1] for joints, _ in seen if (t := torso_segment(joints, aspect))]
    if len(torsos) < 8:
        return None

    def travel(part: str) -> list[float]:
        out = []
        for name in (f"left_{part}", f"right_{part}"):
            at = [(to_first @ (*j[name][:2], 1.0))[:2] * (aspect, 1.0) for j, to_first in seen if name in j]
            if len(at) >= max(8, SEEN_SHARE * len(seen)):
                extent = np.ptp(np.percentile(at, (5, 95), axis=0), axis=0)
                out.append(float(np.linalg.norm(extent)) / float(np.median(torsos)))
        return out

    hands = travel("wrist")
    if not hands:
        return None
    if max(hands) > STILL_HANDS_TORSOS:
        return False
    body = max((np.mean(sides) for part in ("shoulder", "hip", "knee", "ankle") if (sides := travel(part))),
               default=0.0)
    return True if body >= BODY_OVER_HANDS * max(max(hands), STILL_HANDS_TORSOS) else None


def measure(frames: Sequence[dict], aspect: float) -> dict[str, float]:
    """Degrees swept per ``"<side> <region>"`` and by the ``torso``; unseen chains are absent.

    A limb moves when its middle joint bends, or its upper segment turns both in the picture and against the
    trunk: hanging from a tipping trunk turns it only against the trunk, carried by it only in the picture.
    The hips move when the thigh turns against the trunk.
    """
    seen = _seen(frames, aspect)
    if len(seen) < 8:
        return {}

    def point(joints, part):
        return _mid(joints, part, aspect)

    trunk = np.array([point(j, "hip") - point(j, "shoulder") for j, _ in seen])
    out = {"torso": _sweep(_direction(trunk))}
    for region, chain in LIMBS.items():
        for side in ("left", "right"):
            names = [f"{side}_{part}" for part in chain]
            at = [i for i, (j, _) in enumerate(seen) if all(n in j for n in names)]
            if len(at) < max(8, SEEN_SHARE * len(seen)):
                continue
            points = np.array([[seen[i][0][n][:2] for n in names] for i in at]) * (aspect, 1.0)
            upper, lower = points[:, 1] - points[:, 0], points[:, 2] - points[:, 1]
            picture, against = _direction(upper), _direction(upper) - _direction(trunk[at])
            bend = _bend(upper, lower)
            out[f"{side} {region}"] = max(_sweep(bend), min(_sweep(picture), _sweep(against)))
            if region == "lower_limb":
                out[f"{side} hips"] = _sweep(against)
    return {name: round(value, 1) for name, value in out.items()}


def moving_regions(measured: dict[str, float]) -> list[str]:
    """The definition's regions that move on either side."""
    return [region for region in ("upper_limb", "lower_limb", "hips", "torso")
            if any(value >= MOVES_DEG for name, value in measured.items() if name.split()[-1] == region)]


def apply(contract: dict, measured: dict[str, float], travel: float | None = None) -> dict:
    """``contract`` with the measured moving regions, and what it said before; unchanged when nothing moves.

    A declared torso stays: a small trunk rotation is below what the track shows.
    Arms whose hands stay on the trunk (``travel``, from ``hand_travel``) while it carries the bar are holding it:
    their angles read as moving when the upper arm points at the camera.
    """
    moving = moving_regions(measured)
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or {}
    if (definition.get("barPosition") in TRUNK_BAR and travel is not None and travel < HAND_TRAVEL_TORSOS):
        moving = [region for region in moving if region != "upper_limb"]
    if not moving:
        return contract
    declared = list(contract.get("primaryMovingRegions") or [])
    if "torso" in declared and "torso" not in moving:
        moving.append("torso")
    facts = {"primaryMovingRegions": moving,
             "referenceRegions": [r for r in contract.get("referenceRegions") or [] if r not in moving],
             "mustBeVisibleRegions": list(dict.fromkeys([*contract.get("mustBeVisibleRegions", []), *moving]))}
    out = {**contract, **facts, "measuredMovement": {
        "degrees": measured, "handTravelTorsos": travel, "declaredMovingRegions": declared}}
    if spec := contract.get("observableMotionSpec"):
        out["observableMotionSpec"] = {**spec, **facts}
    return out


def _posture(frames: Sequence[dict], aspect: float) -> dict | None:
    """Per seen frame: torso lean from vertical, the more bent knee's angle and the ankle spread per shoulder
    width (both NaN when not readable); and the median shoulder width in torso lengths."""
    seen = _seen(frames, aspect)
    if len(seen) < 8:
        return None
    length = float(np.median([torso[1] for _, torso in seen]))

    def at(joints, name):
        return np.array(joints[name][:2], float) * (aspect, 1.0) if name in joints else None

    lean, knee, spread, shoulders = [], [], [], []
    for joints, _ in seen:
        up = _mid(joints, "shoulder", aspect) - _mid(joints, "hip", aspect)
        lean.append(np.degrees(np.arctan2(abs(up[0]), -up[1])))
        angles = []
        for side in ("left", "right"):
            hip, mid, ankle = (at(joints, f"{side}_{part}") for part in LIMBS["lower_limb"])
            if hip is None or mid is None or ankle is None:
                continue
            thigh, shank = hip - mid, ankle - mid
            a, b = np.linalg.norm(thigh), np.linalg.norm(shank)
            if min(a, b) >= SEGMENT_TORSOS * length:
                angles.append(np.degrees(np.arccos(np.clip(thigh @ shank / (a * b), -1.0, 1.0))))
        knee.append(min(angles, default=np.nan))
        widths = []
        for part in ("shoulder", "ankle"):
            left, right = at(joints, f"left_{part}"), at(joints, f"right_{part}")
            widths.append(np.nan if left is None or right is None else float(np.linalg.norm(left - right)))
        shoulders.append(widths[0] / length)
        spread.append(widths[1] / widths[0] if widths[0] > 0 else np.nan)
    if np.isnan(shoulders).all():
        return None
    return {"lean": np.array(lean), "knee": np.array(knee), "spread": np.array(spread),
            "shoulders": float(np.nanmedian(shoulders))}


def _shown(claim: str, wanted: str, track: dict, ends: np.ndarray) -> tuple[str, float] | None:
    """(what the track shows instead of ``wanted``, the value that says so); ``None`` when it agrees or cannot say."""
    view = track["shoulders"]
    if claim == "torsoOrientation":
        lean = track["lean"]
        low, high = np.percentile(lean, (5, 95))
        if wanted == "upright" and low > TILTED_DEG:
            return ("horizontal" if low >= LYING_DEG else "hinged"), float(low)
        if wanted == "hinged" and view <= FRONTAL_SHOULDERS:
            high = np.percentile(lean[ends], 95)
            return ("upright", float(high)) if high <= UPRIGHT_DEG else None
        # a body lying towards the camera looks upright, but then shows its shoulders' full width
        if wanted == "horizontal" and view <= FRONTAL_SHOULDERS / 2 and high <= UPRIGHT_DEG:
            return "upright", float(high)
        return None
    if claim == "kneeState":
        knee = track["knee"][~np.isnan(track["knee"])]
        if len(knee) < max(8, SEEN_SHARE * len(track["knee"])):
            return None
        low, high = np.percentile(knee, (5, 95))
        if wanted == "extended" and high < BENT_KNEE_DEG:
            return "flexed", float(high)
        if wanted in ("flexed", "deep_flexion") and view <= FRONTAL_SHOULDERS and low >= STRAIGHT_KNEE_DEG:
            return "extended", float(low)
        return None
    # Feet: only from the front, standing at the ends of the cut, and only a gross difference. A fore-and-aft
    # split does not show there.
    spread = track["spread"][ends]
    spread = spread[~np.isnan(spread)]
    if view < FRONT_SHOULDERS or wanted not in ("narrow", "shoulder_width", "wide") or len(spread) < 3 \
            or np.percentile(track["lean"][ends], 95) > UPRIGHT_DEG:
        return None
    value = float(np.median(spread))
    if value > 1.8 and wanted != "wide":
        return "wide", value
    if value < 1.0 and wanted == "wide":
        return ("narrow" if value < 0.35 else "shoulder_width"), value
    if value < 0.35 and wanted == "shoulder_width":
        return "narrow", value
    return None


def out_of_step(frames: Sequence[dict], aspect: float) -> dict[str, float]:
    """``{"arms"/"legs": correlation}`` of the limb pairs the track plainly shows taking turns."""
    seen = [joints for joints, _ in _seen(frames, aspect)]
    out = {}
    for limbs, region in MIRRORABLE.items():
        names = [[f"{side}_{part}" for part in LIMBS[region]] for side in ("left", "right")]
        both = [j for j in seen if all(n in j for chain in names for n in chain)]
        if len(both) < max(8, SEEN_SHARE * len(seen)):
            continue
        bends = []
        for chain in names:
            points = np.array([[j[n][:2] for n in chain] for j in both]) * (aspect, 1.0)
            bends.append(_bend(points[:, 1] - points[:, 0], points[:, 2] - points[:, 1]))
        if min(np.ptp(np.percentile(b, (5, 95))) for b in bends) < MOVES_DEG or np.median(np.abs(bends[0] - bends[1])) <= SIDES_APART_DEG:
            continue
        together = float(np.corrcoef(*bends)[0, 1])
        if together <= OUT_OF_STEP:
            out[limbs] = round(together, 2)
    return out


def _check_mirrored(contract: dict, frames: Sequence[dict], aspect: float) -> dict:
    """``contract`` against a claim that both arms or legs move alike. Unless the plan or a person gave it
    (``executionGiven``), a drafted one the track contradicts becomes unconstrained, in the definition too."""
    claimed = contract.get("bilateralExecution") or {}
    apart = {limbs: value for limbs, value in out_of_step(frames, aspect).items() if claimed.get(limbs) == "mirrored"}
    if not apart:
        return contract
    drafted = bool(contract.get("poseDrafted")) and not contract.get("executionGiven")
    found = [{"when": "throughout", "claim": limbs, "declared": "mirrored", "shown": "out of step",
              "measured": value, "corrected": drafted} for limbs, value in apart.items()]
    out = {**contract, "postureCheck": [*(contract.get("postureCheck") or []), *found]}
    if drafted:
        execution = {**claimed, **{limbs: "unconstrained" for limbs in apart}}
        context = contract["motionContext"]
        definition = {**context["exerciseDefinition"], "bilateralExecution": execution}
        out.update(bilateralExecution=execution, motionContext={**context, "exerciseDefinition": definition})
    return out


def pivots_about_knees(frames: Sequence[dict], aspect: float) -> float | None:
    """The knee-to-shoulder length ratio when, on every side seen, that line turns about the knee by ``MOVES_DEG``
    or more, the knee opens or closes as much, and the line keeps its length; else ``None``."""
    seen = _seen(frames, aspect)
    if len(seen) < 8 or (track := _posture(frames, aspect)) is None or track["shoulders"] > FRONTAL_SHOULDERS:
        return None  # towards the camera a length says nothing
    ratios = []
    for side in ("left", "right"):
        names = [f"{side}_{part}" for part in ("shoulder", "knee", "ankle")]
        at = [j for j, _ in seen if all(n in j for n in names)]
        if len(at) < max(8, SEEN_SHARE * len(seen)):
            continue
        points = np.array([[j[n][:2] for n in names] for j in at]) * (aspect, 1.0)
        line, shank = points[:, 0] - points[:, 1], points[:, 2] - points[:, 1]
        length = np.linalg.norm(line, axis=1)
        ratio = float(np.percentile(length, 5) / max(np.percentile(length, 95), 1e-9))
        if ratio < RIGID_LINE or min(_sweep(_direction(line)), _sweep(_bend(-line, shank))) < MOVES_DEG:
            return None
        ratios.append(ratio)
    return round(min(ratios), 2) if ratios else None


def _check_body_line(contract: dict, frames: Sequence[dict], aspect: float) -> dict:
    """``contract`` declaring the line a knee pivot keeps. Unless the plan or a person gave the movement's sentence
    (``actionGiven``), a drafted contract takes the measured sentence, and its hips no longer count as moving."""
    context = contract.get("motionContext") or {}
    definition = context.get("exerciseDefinition") or {}
    if definition.get("bodyLine") or (ratio := pivots_about_knees(frames, aspect)) is None:
        return contract
    drafted = bool(contract.get("poseDrafted")) and not contract.get("actionGiven")
    found = {"when": "throughout", "claim": "bodyLine", "declared": "not stated", "shown": "knees_to_shoulders",
             "measured": ratio, "corrected": drafted}
    out = {**contract, "postureCheck": [*(contract.get("postureCheck") or []), found]}
    if not drafted:
        return out
    definition = {**definition, "bodyLine": "knees_to_shoulders", "definingAction": PIVOT_ACTION}
    out.update(bodyLine="knees_to_shoulders", definingAction=PIVOT_ACTION,
               motionContext={**context, "exerciseDefinition": definition})
    spec = dict(out.get("observableMotionSpec") or {})
    for holder in (out, spec):
        for key in ("primaryMovingRegions", "referenceRegions", "mustBeVisibleRegions"):
            if key in holder:
                holder[key] = [region for region in holder[key] if region != "hips"]
    if spec:
        out["observableMotionSpec"] = spec
    return out


def check_posture(contract: dict, frames: Sequence[dict], aspect: float) -> dict:
    """``contract`` against what the cut shows: its start and end posture, limbs said to move alike, and a body held
    straight from the knees. A drafted
    claim is corrected; a given one is left as it is. Either way ``postureCheck`` lists each disagreement."""
    contract = _check_body_line(_check_mirrored(contract, frames, aspect), frames, aspect)
    track = _posture(frames, aspect)
    if track is None:
        return contract
    size = max(3, round(END_SHARE * len(track["lean"])))
    first, last = np.zeros(len(track["lean"]), bool), np.zeros(len(track["lean"]), bool)
    first[:size], last[-size:] = True, True
    returns = contract.get("completionMode") != "distinct_end_state"  # otherwise both ends show the same position
    drafted = bool(contract.get("poseDrafted"))
    out, found = dict(contract), list(contract.get("postureCheck") or [])
    checked = len(found)
    for when, ends in (("start", first), ("end", last)):
        key = f"{when}PoseConstraints"
        for claim in ("torsoOrientation", "kneeState", "stance"):
            wanted = (contract.get(key) or {}).get(claim)
            shown = wanted and _shown(claim, wanted, track, first | last if returns else ends)
            if not shown:
                continue
            found.append({"when": when, "claim": claim, "declared": wanted, "shown": shown[0],
                          "measured": round(shown[1], 2), "shoulderWidthTorsos": round(track["shoulders"], 2),
                          "corrected": drafted})
            if drafted:
                out[key] = {**out[key], claim: shown[0]}
    return {**out, "postureCheck": found} if len(found) > checked else contract


def posture_notes(contract: Mapping) -> list[str]:
    """One line per disagreement ``check_posture`` recorded."""
    return [f"{row['when']} {row['claim']}: definition said {row['declared']}, the track shows {row['shown']} "
            f"({'corrected' if row['corrected'] else 'given definition kept: mismatch'}; measured {row['measured']})"
            for row in contract.get("postureCheck") or []]
