"""A foot resting on a pedal: the ball of the drawn sole flat on the platform, over the spindle.

A pedal is too small a support for "the foot is somewhere on it". The simulation holds it where this module says,
the drawn platform is built from the same numbers, and the exported movement is measured against them.

A pedal object of the scene names its foot (``restingFoot``) and its spindle's world direction (``axle``). Its
poses put the origin on the spindle and turn the platform with the foot (x across, y up, z forward).
"""
from __future__ import annotations

from typing import Mapping

import numpy as np
from scipy.spatial.transform import Rotation

from ..contracts import Check
from ..mannequin import SHOE_STATIONS
from .geometry import joint_index, unit

OWNER = "physics.pedals"
BALL_STATION = max(SHOE_STATIONS, key=lambda station: station[1])[0]  # heel -> toe: the drawn shoe's widest section
PEDAL_TOP_M = .022                      # spindle centre below the platform face the sole rests on
PLATFORM_HALF_M = (.045, .008, .035)    # across, thick, along
SPINDLE_GRIP_M = .025                   # the two points across the platform that hold the sole level and straight
# the sole touches (gap), its ball is over the spindle, and it is flat and straight on it
LIMITS = dict(gap_m=.005, fore_aft_m=.015, lateral_m=.015, flush_deg=5., roll_yaw_deg=5.)


def platform_parts() -> list[dict]:
    """The drawn platform, in the pedal's own frame."""
    x, y, z = PLATFORM_HALF_M
    return [dict(shape="box", role="grip", start=[-x, PEDAL_TOP_M - 2 * y, -z], end=[x, PEDAL_TOP_M, z], radius=0)]


def pedal_contacts(payload: Mapping) -> dict[str, dict[str, np.ndarray]]:
    """Per resting foot, (T,) of each measure in ``LIMITS``, taken from what the players draw: joints, shoe
    orientation and the pedal's pose."""
    scene = (payload.get("equipmentConstraints") or {}).get("scene") or {}
    pedals = [o for o in scene.get("objects", ()) if o.get("restingFoot")]
    if not pedals:
        return {}
    frames, out = payload["frames"], {}
    names = list(frames[0]["joints"])
    ix = joint_index(names)
    points = np.array([[f["joints"][n] for n in names] for f in frames], float)
    for obj in pedals:
        side = obj["restingFoot"]
        geometry = payload["nativeFootGeometry"]["sides"][side]
        ankle, foot = points[:, ix[f"{side}_ankle"]], points[:, ix[f"{side}_foot"]]
        length = np.linalg.norm(foot - ankle, axis=1, keepdims=True)
        axes = {key: np.array([f["shoeOrientation"][side][key] for f in frames], float) for key in ("forward", "side")}
        forward = unit(axes["forward"], np.array([0., 0., 1.]))
        lateral = unit(axes["side"] - forward * np.sum(axes["side"] * forward, 1, keepdims=True), np.array([1., 0., 0.]))
        up = np.cross(lateral, forward)
        scale = length / geometry["ankleToFootJointLengthMeters"]
        heel, toe = (np.array(geometry[k + "FromAnkleLocalMeters"], float) for k in ("heel", "toe"))
        at = lambda station: ankle + sum(axis * value for axis, value in zip(
            (forward, lateral, up), np.moveaxis(scale * (heel + (toe - heel) * station), -1, 0)[..., None]))
        ball, along = at(BALL_STATION), unit(at(1.) - at(0.), np.array([0., 0., 1.]))
        sole_normal = unit(np.cross(lateral, along), np.array([0., 1., 0.]))

        poses = obj["poses"] if len(obj["poses"]) == len(frames) else obj["poses"] * len(frames)
        spindle = np.array([p["translation"] for p in poses], float)
        turn = Rotation.from_quat([p["quaternionXYZW"] for p in poses]).as_matrix()
        face_up, face_ahead = turn[:, :, 1], turn[:, :, 2]
        axle = np.array(obj["axle"], float) / np.linalg.norm(obj["axle"])
        rise = np.sum((ball - spindle) * face_up, 1)
        offset = ball - spindle - face_up * rise[:, None]
        degrees = lambda cosine: np.degrees(np.arccos(np.clip(cosine, -1., 1.)))
        out[side] = dict(gap_m=rise - PEDAL_TOP_M, fore_aft_m=np.sum(offset * face_ahead, 1),
                         lateral_m=offset @ axle, flush_deg=degrees(np.sum(sole_normal * face_up, 1)),
                         roll_yaw_deg=degrees(np.abs(lateral @ axle)))
    return out


def pedal_checks(payload: Mapping) -> tuple[Check, ...]:
    """One gate per measure: the worst frame of either foot."""
    feet = pedal_contacts(payload)
    if not feet:
        return ()
    return tuple(Check(f"pedal_{name}", value <= limit, value, limit, OWNER) for name, limit in LIMITS.items()
                 for value in [max(float(np.abs(measured[name]).max()) for measured in feet.values())])
