"""Keep the drawn body out of the floor and the pads.

Grounding and bench inference start from joints and the torso shell; the watch also draws limbs, head, hands
and feet. Here those move the equipment, or the whole body where only that can work, and the exported
movement is checked against the same volume.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Mapping

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.spatial.transform import Rotation

from ..contracts import Check
from .body import lying
from .drawn_body import (SIDES, DrawnBody, _surface_samples, box_penetration, floor_heights, head_penetration,
                         load_movement)
from .native_foot import native_foot_payload
from .pedals import pedal_checks
from .support import PENETRATION_LIMIT_M, Pad
from .torso import torso_shell

OWNER = "physics.drawn_body"
CLEARANCE_M = PENETRATION_LIMIT_M - .002   # solved inside the gate, leaving room for the curve between frames
SMOOTH_SECONDS = .05
MAX_PROP_TILT_RAD = np.radians(5.)
MAX_YIELD_M = .05   # a pad is lowered this far at most for a part it does not carry; deeper is not resting on it
# Drawn parts a pad carries, by the joint that rests on it. It is lowered under these; others it is cut back from.
CARRIED = {"spine3": ("torso", "neck", "head"), "hip": ("hips",), "knee": ("knee", "shin"),
           "ankle": ("ankle", "foot"), "wrist": ("wrist", "hand")}
AXIAL = ("hips", "torso", "neck", "head")
ARM = ("upper_arm", "elbow", "forearm", "wrist", "hand")
LEG = ("shin", "ankle", "foot")


def drawn_body(points: np.ndarray, names, extras: list[Mapping] | None = None, loop: bool = True) -> DrawnBody:
    """The drawn body of fitted joints; ``extras`` are the per-frame foot axes as they will be exported."""
    bones = shoes = None
    if extras:
        bones = [{tuple(k.split("->", 1)): np.asarray(v, float) for k, v in row["boneSides"].items()}
                 for row in extras]
        shoes = [{side: np.asarray(v["side"], float) for side, v in row["shoeOrientation"].items()} for row in extras]
    return DrawnBody(np.asarray(points, float), tuple(names), native_foot_payload()["sides"], bones, shoes, loop)


def lift_off_floor(points: np.ndarray, names, floor_y: float, fps: float, *, loop: bool = True) -> np.ndarray:
    """Raise a lying body on the frames where a curl or a tilt takes its trunk under the floor.

    Grounding shifts the whole clip by the trunk's median height, which leaves half the frames below it.
    Only lifts, never presses down; returns ``points`` unchanged for any other pose.
    """
    if not lying(points, names):
        return points
    deficit = np.maximum(floor_y - torso_shell(points, names)[:, :, 1].min(axis=1) - PENETRATION_LIMIT_M / 2, 0.)
    if not deficit.any():
        return points
    sigma, mode = SMOOTH_SECONDS * fps, "wrap" if loop else "nearest"
    radius = max(1, int(np.ceil(2 * sigma)))
    # The maximum over the filter's own support keeps the smoothed lift at or above what each frame needs.
    lift = gaussian_filter1d(maximum_filter1d(deficit, 2 * radius + 1, mode=mode), sigma, mode=mode, radius=radius)
    out = points.copy()
    out[:, :, 1] += lift[:, None]
    return out


def level_prop(points: np.ndarray, body: DrawnBody, floor_y: float) -> np.ndarray:
    """A held pose propped on an arm and a leg: tilt it rigidly about the foot until the arm is out of the floor.

    Moving the floor instead would leave the foot in the air. Returns ``points`` unchanged if nothing sinks,
    or if only a large tilt would free it (validation then reports it).
    """
    lows = {group: (np.inf, None) for group in ("arm", "leg")}
    for t in range(len(body)):
        for name, (vertices, _) in body.frame(t).items():
            part = name.split("_", 1)[-1]
            group = "arm" if part in ARM else "leg" if part in LEG else None
            if group and vertices[:, 1].min() < lows[group][0]:
                lows[group] = float(vertices[:, 1].min()), vertices[vertices[:, 1].argmin()]
    (low, arm), (_, foot) = lows["arm"], lows["leg"]
    rise = floor_y - CLEARANCE_M - low
    if rise <= 0 or arm is None or foot is None:
        return points
    lever = (arm - foot) * [1., 0., 1.]
    length = np.linalg.norm(lever)
    if length < 1e-6 or rise / length > MAX_PROP_TILT_RAD:
        return points
    turn = Rotation.from_rotvec(rise / length * np.cross(lever / length, [0., 1., 0.]))
    return foot + turn.apply((points - foot).reshape(-1, 3)).reshape(points.shape)


def _near(body: DrawnBody, pads: list[Pad]) -> list[dict[str, np.ndarray]]:
    """Per pad, {part: surface points in pad coordinates} within its footprint, up to just over its top face."""
    found: list[dict[str, list]] = [{} for _ in pads]
    for t in range(len(body)):
        for name, (vertices, faces) in body.frame(t).items():
            for pad, rows in zip(pads, found):
                low = np.array([-pad.half_x, -np.inf, -pad.half_z])
                high = np.array([pad.half_x, PENETRATION_LIMIT_M, pad.half_z])
                corners = ((vertices - pad.center) @ pad.axes)[faces]
                touching = np.all((corners.max(1) > low) & (corners.min(1) < high), axis=1)
                if touching.any():
                    samples = _surface_samples(corners[touching])
                    samples = samples[np.all((samples > low) & (samples < high), axis=1)]
                    rows.setdefault(name, []).append(samples)
    return [{name: np.concatenate(chunks) for name, chunks in rows.items()} for rows in found]


def _carried(pad: Pad) -> tuple[str, ...]:
    out = []
    for joint in pad.support_joints:
        side, _, part = joint.partition("_")
        for name in CARRIED[part if side in SIDES else joint]:
            out.append(name if name in AXIAL else f"{side}_{name}")
    return tuple(out)


def _clear_pad(pad: Pad, parts: dict[str, np.ndarray]) -> Pad:
    if not any(len(v) for v in parts.values()):
        return pad
    carried = _carried(pad)
    samples = np.concatenate(list(parts.values()))
    trimmable = np.concatenate([np.full(len(v), name not in carried) for name, v in parts.items()])
    resting = ~trimmable & (np.abs(samples[:, 1]) <= PENETRATION_LIMIT_M)
    bounds = np.array([[-pad.half_x, -pad.half_z], [pad.half_x, pad.half_z]])
    flat, height, top = samples[:, [0, 2]], samples[:, 1], 0.
    held = (np.array([flat[resting].min(0), flat[resting].max(0)]) if resting.any() else None)
    # A limb that crosses the carried part itself cannot be cut away from the pad.
    stuck = trimmable.copy()
    if held is not None:
        stuck &= np.all((flat > held[0] + CLEARANCE_M) & (flat < held[1] - CLEARANCE_M), axis=1)
    for _ in range(128):
        # Distance to the nearest face of the pad's box as it now stands.
        overlap = np.minimum(np.minimum(flat - bounds[0], bounds[1] - flat).min(1),
                             np.minimum(top - height, height - top + pad.thickness))
        # One that would take the pad too far down is left where it is; validation reports it.
        overlap = np.where(stuck & (top - overlap + CLEARANCE_M < -MAX_YIELD_M), -np.inf, overlap)
        worst = int(np.argmax(overlap))
        if overlap[worst] <= CLEARANCE_M:
            break
        moves = []  # (distance moved, side, axis, new edge) that frees the point and cuts no carried part
        if trimmable[worst] and held is not None:
            for axis in (0, 1):
                for side, sign in ((0, 1.), (1, -1.)):
                    edge = flat[worst, axis] - sign * CLEARANCE_M
                    if sign * (held[side, axis] - edge) >= 0:
                        moves.append((sign * (edge - bounds[side, axis]), side, axis, edge))
        if moves:
            # Shorten before narrowing: the width is what makes it read as a bench.
            _, side, axis, edge = min(moves, key=lambda move: (move[2], move[0]))
            bounds[side, axis] = edge
        else:
            top -= float(overlap[worst]) - CLEARANCE_M + 1e-4
    middle, half = bounds.mean(0), (bounds[1] - bounds[0]) / 2
    return replace(pad, center=pad.center + pad.axes @ [middle[0], top, middle[1]],
                   half_x=float(half[0]), half_z=float(half[1]))


def clear_pads(pads: list[Pad], body: DrawnBody) -> list[Pad]:
    """Pads cut back from limbs that pass them, then lowered under what they carry, or slightly under a limb
    that cannot be cut away without cutting that."""
    return [_clear_pad(pad, parts) for pad, parts in zip(pads, _near(body, pads))]


RACK_CLEARANCE_M = .05  # free space beyond the entire moving envelope


def rack_gaps(rack, bar, body):
    """Signed clearances along rack depth. A separating plane covers every post, foot and cup."""
    pose, = rack["poses"]
    direction = Rotation.from_quat(pose["quaternionXYZW"]).apply([0., 0., 1.])
    front = np.dot(pose["translation"], direction) + min(
        min(p["start"][2], p["end"][2]) - (0. if p["shape"] == "box" else p["radius"])
        for p in rack["parts"])
    if isinstance(body, DrawnBody):
        reach = max(float((vertices @ direction).max()) for t in range(len(body))
                    for vertices, _ in body.frame(t).values())
    else:  # provisional joint track before playback has generated shoe and grip frames
        reach = float((body @ direction).max())
    centers = np.array([p["translation"] for p in bar["poses"]])
    axis = Rotation.from_quat([p["quaternionXYZW"] for p in bar["poses"]]).apply([1., 0., 0.])
    projection = axis @ direction
    radial = np.sqrt(np.maximum(0., 1. - projection ** 2))
    extent = np.maximum.reduce([projection * p[end][0] + radial * p["radius"]
                                for p in bar["parts"] for end in ("start", "end")])
    return direction, float(front - reach), float(front - np.max(centers @ direction + extent))


def place_rack(rack, bar, body):
    """Move only the fixed frame, using the worst clearance over the whole repetition."""
    direction, athlete, implement = rack_gaps(rack, bar, body)
    pose, = rack["poses"]
    pose["translation"] = (pose["translation"] + direction * (RACK_CLEARANCE_M - min(athlete, implement))).tolist()


def rack_pair(payload):
    objects = ((payload.get("equipmentConstraints") or {}).get("scene") or {}).get("objects", ())
    # Other fixed props (e.g. bike frames and restraints) also serialize as RACK.
    rack = next((o for o in objects if o.get("barbellRack")), None)
    if rack is not None:
        return rack, next(o for o in objects if o["kind"] == "BARBELL")


def fit_drawn_rack(payload):
    # The simulation replaces provisional bar poses and shoe orientations after serialization.
    if pair := rack_pair(payload):
        place_rack(*pair, load_movement(payload)[0])


def drawn_checks(payload: Mapping) -> tuple[Check, ...]:
    """The exported movement against its own floor, pads, pedals and rack, and its implements against its head."""
    body, floor_y, pads = load_movement(payload)
    floor = 0. if floor_y is None else max(float(-v.min()) for v in floor_heights(body, floor_y).values())
    _, overlap = box_penetration(body, pads) if pads else ({}, {})
    pad = max((float(v.max()) for v in overlap.values()), default=0.)
    checks = tuple(Check(name, value <= PENETRATION_LIMIT_M, max(value, 0.), PENETRATION_LIMIT_M, OWNER)
                 for name, value in (("drawn_floor_penetration_m", floor), ("drawn_pad_penetration_m", pad),
                                     ("drawn_head_penetration_m", head_penetration(payload, body))))
    if pair := rack_pair(payload):
        _, athlete, implement = rack_gaps(*pair, body)
        checks += tuple(Check(name, gap >= 0., gap, 0., OWNER) for name, gap in
                        (("rack_body_clearance_m", athlete), ("rack_bar_clearance_m", implement)))
    return checks + pedal_checks(payload)


# the drawn parts that rest, for each region a definition may require on a support
REGION_PARTS = {"hand": CARRIED["wrist"], "foot": CARRIED["ankle"], "knee": CARRIED["knee"],
                "forearm": ("forearm", "elbow"), "hips": ("hips",), "torso": ("torso", "hips")}
SUPPORT_REACH_M = .03    # a required part further than this from its support, most of the time, does not rest on it


def required_support_checks(payload: Mapping, supports) -> tuple[Check, ...]:
    """Every support the approved definition requires, met by the movement as drawn: the part lies on the floor or
    on the top of a drawn pad. ``supports``: (region, side, surface) rows; "either" is judged on the better side.
    The value is the median distance, 1 m where the part is mostly not even over a support."""
    if not supports:
        return ()
    body, floor_y, pads = load_movement(payload)
    frames = [body.frame(t) for t in range(len(body))]

    def distance(names, floor: bool) -> float:
        out = np.full(len(frames), np.inf)
        for t, frame in enumerate(frames):
            for name in names:
                if name not in frame:
                    continue
                vertices, faces = frame[name]
                if floor:
                    out[t] = min(out[t], abs(float(vertices[:, 1].min()) - (floor_y or 0.)))
                    continue
                for pad in pads:
                    points = _surface_samples(((vertices - pad.center[t]) @ pad.axes[t])[faces])
                    over = points[(points[:, 0] > pad.low[0]) & (points[:, 0] < pad.high[0])
                                  & (points[:, 2] > pad.low[2]) & (points[:, 2] < pad.high[2])]
                    if len(over):
                        out[t] = min(out[t], abs(float(over[:, 1].min() - pad.high[1])))
        return float(min(np.median(out), 1.))

    checks = []
    for region, side, surface in supports:
        parts = REGION_PARTS.get(region)
        if not parts:
            continue
        sides = [""] if region in AXIAL or region == "torso" else \
            ["left_", "right_"] if side in ("both", "either") else [f"{side}_"]
        found = [distance([s + p for p in parts], surface == "floor") for s in sides]
        value = min(found) if side == "either" else max(found)
        checks.append(Check(f"required_support_m:{side}_{region}:{surface}", value <= SUPPORT_REACH_M, value,
                            SUPPORT_REACH_M, OWNER))
    return tuple(checks)
