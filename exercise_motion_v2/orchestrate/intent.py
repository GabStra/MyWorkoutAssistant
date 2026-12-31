"""Does the exported figure do what the approved definition says? Measured from its 3D joints.

Only the definition and the payload are read, never the source video: a generated movement is a best
attempt at the exercise, not a copy of the footage. A fact the definition does not state is not judged,
it is listed as unchecked.
"""
from __future__ import annotations

from typing import Mapping

import numpy as np

from ..contracts import normalize_execution
from ..implements import FREE_WEIGHTS, HELD_KINDS

SIDES = ("left", "right")
MOVES_DEG = 20.0            # smaller excursions are posture noise, not a movement (as in source_agreement)
SAME_SIDE_DEG = 20.0        # mirrored limbs may differ by this much (as the source articulation gate)
PLANTED_TRAVEL = 0.05       # fraction of leg length a planted foot may travel (as in video_match)
STRAIGHT_KNEE_DEG, FLEXED_KNEE_DEG, DEEP_KNEE_DEG = 165.0, 150.0, 90.0
BACKWARD_FRAMES = 0.1       # share of frames with a backward knee beyond which the anatomy is wrong
# Which joint angles carry each region the definition can name; other names are not judged.
ARM_SIGNALS = ("elbow", "arm", "arm_outward")
REGIONS = {"upper_limb": ARM_SIGNALS, "hands": ARM_SIGNALS, "elbows": ("elbow",),
           "lower_limb": ("knee", "leg"), "knees": ("knee",), "hips": ("leg",), "torso": ("trunk",)}
MIRRORED = {"arms": ARM_SIGNALS, "legs": ("knee", "leg")}
# Height over the floor of the trunk surface under a part resting on it, metres (payload trunkSurfaceHeightM).
# Figures lying flat keep it within 0.016 (95th percentile 0.05); floating or bridged ones start at 0.11.
RESTING_GAP_M, RESTING_PEAK_M = 0.05, 0.10
TRUNK_PARTS = ("hip", "lower_back", "front_torso", "upper_back")
ACCESSORIES = {"bench": "BENCH", "ring": "RINGS", "rack": "RACK"}


def _angle(u, v) -> np.ndarray:
    cosine = np.sum(u * v, -1) / np.maximum(np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1), 1e-9)
    return np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))


def _range(values) -> float:
    return float(np.percentile(values, 95) - np.percentile(values, 5))


class _Figure:
    """Joint tracks (T, 3) of one payload and the angle signals the checks read."""

    def __init__(self, frames):
        self.at = {name: np.array([row["joints"][name] for row in frames], float) for name in frames[0]["joints"]}
        at = self.at
        self.shoulders = (at["left_shoulder"] + at["right_shoulder"]) / 2
        self.pelvis = (at["left_hip"] + at["right_hip"]) / 2
        self.up = self.shoulders - self.pelvis
        self.signals = {("trunk", ""): _angle(self.up, np.array([0.0, 1.0, 0.0]))}
        for side in SIDES:
            s, e, w, h, k, a = (at[f"{side}_{part}"] for part in
                                ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"))
            # A horizontal sweep can leave the angle to the spine unchanged. The outward
            # shoulder axis captures that sweep in the torso frame, including on a hinge.
            self.signals.update({("arm_outward", side): _angle(e - s, s - self.shoulders),
                                 ("elbow", side): _angle(s - e, w - e), ("arm", side): _angle(e - s, -self.up),
                                 ("knee", side): _angle(h - k, a - k), ("leg", side): _angle(k - h, -self.up)})

    def excursion(self, kind: str, side: str | None = None) -> float:
        return max(_range(v) for (name, on), v in self.signals.items()
                   if name == kind and (side is None or on == side))

    def region(self, region: str, side: str | None = None) -> float:
        return max(self.excursion(kind, None if kind == "trunk" else side) for kind in REGIONS[region])

    def backward_knees(self) -> float:
        """Share of frames with a knee off the hip-to-ankle line towards the back of the pelvis."""
        forward = np.cross(self.at["left_hip"] - self.at["right_hip"], self.up)
        forward /= np.maximum(np.linalg.norm(forward, axis=1, keepdims=True), 1e-9)
        bad = np.zeros(len(forward), bool)
        for side in SIDES:
            hip, knee, ankle = (self.at[f"{side}_{part}"] for part in ("hip", "knee", "ankle"))
            line = (ankle - hip) / np.maximum(np.linalg.norm(ankle - hip, axis=1, keepdims=True), 1e-9)
            offset = knee - hip - line * np.sum((knee - hip) * line, axis=1, keepdims=True)
            back = np.sum(offset * forward, axis=1) < -0.5 * np.linalg.norm(offset, axis=1)
            bad |= back & (self.signals[("knee", side)] < STRAIGHT_KNEE_DEG)
        return float(bad.mean())


def working_side(joints, names, declared: str) -> str:
    """The hand holding a single implement: the arm measured to work in this window.

    The declared side is one value per exercise, while a video may demonstrate either side. It stands
    unless the other arm clearly moves more in the footage actually used.
    """
    figure = _Figure([{"joints": dict(zip(names, row))} for row in joints])
    moved = {side: figure.region("upper_limb", side) for side in SIDES}
    if declared not in SIDES:
        return max(SIDES, key=lambda side: moved[side])
    other = "left" if declared == "right" else "right"
    return other if moved[other] - moved[declared] > MOVES_DEG else declared


def _movement(figure: _Figure, contract: Mapping, held: list[str]) -> list[str]:
    """What moves, what stays still, and how the two sides relate."""
    mode, problems = contract.get("completionMode"), []
    if mode == "stable_hold":
        worst = max(figure.excursion(kind) for kind, _ in figure.signals)
        return [f"a hold moves {worst:.0f} degrees"] if worst > MOVES_DEG else []
    primary = [r for r in contract.get("primaryMovingRegions") or [] if r in REGIONS]
    for region in primary:
        if figure.region(region) <= MOVES_DEG:
            problems.append(f"{region} should move but moves {figure.region(region):.0f} degrees")
    most = max((figure.region(r) for r in primary), default=0.0)
    covered = {kind for r in primary for kind in REGIONS[r]}
    for region in contract.get("referenceRegions") or []:
        if region in REGIONS and not covered & set(REGIONS[region]) and figure.region(region) > most:
            problems.append(f"{region} should stay still but moves more than anything that should move")
    exec_cfg = normalize_execution(contract.get("bilateralExecution"), contract)
    for limbs, kinds in MIRRORED.items():
        if mode != "alternating_pair" and exec_cfg.get(limbs) == "mirrored":
            apart = max(float(np.median(np.abs(figure.signals[(k, "left")] - figure.signals[(k, "right")])))
                        for k in kinds)
            if apart > SAME_SIDE_DEG:
                problems.append(f"{limbs} should match each other but differ by {apart:.0f} degrees")
    if mode == "alternating_pair" and primary:
        # a limb declared mirrored moves both sides together by definition: it cannot be the one that alternates
        together = {k for limbs, kinds in MIRRORED.items()
                    if exec_cfg.get(limbs) == "mirrored" for k in kinds}
        kind = max((k for r in primary for k in REGIONS[r] if k != "trunk" and k not in together),
                   key=lambda k: figure.excursion(k), default=None)
        if kind:
            left, right = (figure.signals[(kind, side)] for side in SIDES)
            if min(_range(left), _range(right)) <= MOVES_DEG:
                problems.append("alternating sides: one side never moves")
            elif float(np.corrcoef(left, right)[0, 1]) >= 0:
                problems.append("alternating sides move together")
    if held and primary:  # one implement in one hand: that side is the working one
        working = held[0]
        idle = "left" if working == "right" else "right"
        if max(figure.region(r, idle) for r in primary if r != "torso") > \
                max(figure.region(r, working) for r in primary if r != "torso"):
            problems.append(f"the empty {idle} side works harder than the {working} hand holding the weight")
    return problems


def _position(figure: _Figure, contract: Mapping) -> tuple[list[str], list[str]]:
    """(problems, facts the definition does not state)."""
    problems, missing = [], []
    for when in ("start", "end"):
        wanted = contract.get(f"{when}PoseConstraints") or {}
        if not wanted:
            missing.append(f"{when}PoseConstraints (body position, knee bend)")
            continue
        trunk = figure.signals[("trunk", "")]
        knee = np.minimum(figure.signals[("knee", "left")], figure.signals[("knee", "right")])
        torso = {"upright": trunk <= 30, "hinged": (trunk > 30) & (trunk < 120),
                 "horizontal": (trunk >= 60) & (trunk <= 120)}.get(wanted.get("torsoOrientation"))
        if torso is not None and not torso.any():
            problems.append(f"{when}: torso is never {wanted['torsoOrientation']}")
        knees = {"extended": knee >= FLEXED_KNEE_DEG, "flexed": knee < FLEXED_KNEE_DEG,
                 "deep_flexion": knee <= DEEP_KNEE_DEG}.get(wanted.get("kneeState"))
        if knees is not None and not knees.any():
            problems.append(f"{when}: knees are never {wanted['kneeState']}")
    return sorted(set(problems)), missing


def _equipment(payload: Mapping, contract: Mapping) -> tuple[list[str], list[str], list[str]]:
    """(problems, unchecked, the hand holding a single free weight)."""
    context = contract.get("motionContext") or {}
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    drawn = [o.get("kind") for o in scene.get("objects", [])]
    kind = str((context.get("primaryEquipment") or {}).get("type") or "")
    problems, unchecked, held = [], [], []
    if kind in FREE_WEIGHTS:
        count = 2 if kind == "DUMBBELLS" else 1
        if drawn.count("DUMBBELL") != count:
            problems.append(f"{count} dumbbell(s) expected, {drawn.count('DUMBBELL')} drawn")
        elif count == 1:
            contacts = next(o for o in scene["objects"] if o["kind"] == "DUMBBELL").get("contacts") or {}
            hands = [name.split("_")[0] for name in contacts if name.endswith("_hand")]
            held = hands if len(hands) == 1 else []  # both hands on the weight: no side works alone
    elif kind in HELD_KINDS:
        if HELD_KINDS[kind] not in drawn:
            problems.append(f"{HELD_KINDS[kind].lower()} expected, not drawn")
    elif kind:
        unchecked.append(f"equipment type {kind}")
    for accessory in context.get("requiredAccessories") or []:
        name = str(accessory.get("name", "")).lower()
        wanted = next((drawn_kind for word, drawn_kind in ACCESSORIES.items() if word in name), None)
        if wanted is None:
            unchecked.append(f"accessory {accessory.get('name')}")
        elif wanted not in drawn:
            problems.append(f"{wanted.lower()} expected, not drawn")
    return problems, unchecked, held


def _resting(payload: Mapping, contacts) -> tuple[list[str], list[str]]:
    """(problems, unchecked): a trunk part declared resting on the floor throughout stays on it."""
    heights = payload.get("trunkSurfaceHeightM") or {}
    problems, unchecked = [], []
    for part in sorted({row["part"] for row in contacts or []
                        if row["part"] in TRUNK_PARTS and row["role"] == "bears" and row["when"] == "throughout"
                        and row["on"] == "floor"}):
        if part not in heights:
            unchecked.append(f"floor contact of {part} (not measured in the figure)")
            continue
        middle, peak = heights[part]
        if middle > RESTING_GAP_M or peak > RESTING_PEAK_M:
            problems.append(f"{part} should rest on the floor but is up to {peak:.2f} m above it")
    return problems, unchecked


def judge(payload: Mapping, contract: Mapping) -> tuple[dict[str, list[str]], list[str]]:
    """({criterion: problems}, facts that could not be checked)."""
    figure = _Figure(payload["frames"])
    equipment, unchecked, held = _equipment(payload, contract)
    position, missing = _position(figure, contract)
    support = []
    definition = (contract.get("motionContext") or {}).get("exerciseDefinition") or contract
    if (definition.get("feetSupport") or contract.get("feetSupport")) == "planted_on_floor":
        for side in SIDES:
            leg = np.linalg.norm(figure.at[f"{side}_hip"] - figure.at[f"{side}_ankle"], axis=1).max()
            travel = np.linalg.norm(np.ptp(figure.at[f"{side}_ankle"], axis=0)) / max(float(leg), 1e-9)
            if travel > PLANTED_TRAVEL:
                support.append(f"planted {side} foot travels {travel:.2f} of the leg")
    lifted, unseen = _resting(payload, definition.get("contacts"))
    support += lifted
    unchecked += unseen
    backward = figure.backward_knees()
    primary = (contract.get("motionContext") or {}).get("primaryEquipment") or {}
    if "CABLE" in str(primary.get("type")) and not definition.get("cableFrom"):
        missing.append("cableFrom and cableHeight (where the pulley is: placed by guess)")
    return ({"movementMatchesIntent": _movement(figure, contract, held),
             "positionMatchesIntent": position,
             "anatomyPlausible": [f"knees bend backwards in {backward:.0%} of frames"] if backward > BACKWARD_FRAMES
             else [],
             "equipmentPlacement": equipment,
             "supportContact": support}, unchecked + missing)
